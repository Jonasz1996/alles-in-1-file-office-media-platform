"""Eigen NFSv3-client voor Externe opslag (RFC 1813, 1833 en 5531), in user space: een
unprivileged LXC kan niets koppelen, dus praat de app zelf NFS. Dezelfde XDR-hulpjes als de eigen
NFS-server (plugin nas-nfs).

- Alleen TCP. De poort van MOUNT komt van de portmapper (111); zonder portmapper (zoals de eigen
  server zonder portmapper) dezelfde poort als NFS.
- AUTH_SYS met een uid en gid naar keuze (standaard 1000): NFS kent geen wachtwoorden, de server
  vertrouwt het IP-adres van het platform.
- Een Linux-server weigert standaard een bronpoort boven 1023 ("secure"). Kan het proces geen
  lage poort nemen (geen root), dan moet de export `insecure` hebben (Linux: in /etc/exports;
  TrueNAS: bij de NFS-dienst "Allow non-root mount" aanzetten).
"""

from __future__ import annotations

import asyncio
import errno
import posixpath
import random
import socket
import struct
from collections.abc import AsyncIterator
from pathlib import Path

from app.extern.base import (
    TIMEOUT,
    Backend,
    ExternError,
    RemoteEntry,
    file_chunks,
    from_timestamp,
)
from app.nas.nfs import MOUNT_PROG, NFS_PROG, PMAP_PROG, Garbage, Reader, Writer

IO = 256 * 1024
NFS3_OK = 0
_STATUS = {
    1: "denied", 2: "not_found", 5: "server", 13: "denied", 17: "exists", 20: "not_dir",
    21: "is_dir", 22: "invalid", 27: "no_room", 28: "no_room", 30: "denied", 63: "invalid",
    66: "not_empty", 69: "no_room", 70: "not_found", 10004: "unsupported",
}  # fmt: skip
GETATTR, SETATTR, LOOKUP, READ, WRITE, CREATE, MKDIR = 1, 2, 3, 6, 7, 8, 9
REMOVE, RMDIR, RENAME, READDIRPLUS, COMMIT = 12, 13, 14, 17, 21


def _fail(status: int) -> ExternError:
    return ExternError(_STATUS.get(status, "server"), f"nfs {status}")


def read_fattr(r: Reader) -> tuple[bool, int, float]:
    """fattr3 → (map?, grootte, mtime)."""
    kind = r.u32()
    r.u32(), r.u32(), r.u32(), r.u32()  # mode, nlink, uid, gid
    size = r.u64()
    r.u64(), r.u32(), r.u32(), r.u64(), r.u64()  # used, rdev, fsid, fileid
    r.u32(), r.u32()  # atime
    sec, nsec = r.u32(), r.u32()
    r.u32(), r.u32()  # ctime
    return kind == 2, size, sec + nsec / 1e9


def post_op_attr(r: Reader) -> tuple[bool, int, float] | None:
    return read_fattr(r) if r.boolean() else None


def skip_wcc(r: Reader) -> None:
    if r.boolean():
        r.u64(), r.u32(), r.u32(), r.u32(), r.u32()
    post_op_attr(r)


def sattr(w: Writer, mode: int | None = None, size: int | None = None) -> Writer:
    if mode is None:
        w.u32(0)
    else:
        w.u32(1).u32(mode)
    w.u32(0).u32(0)  # uid, gid
    if size is None:
        w.u32(0)
    else:
        w.u32(1).u64(size)
    w.u32(1).u32(1)  # atime, mtime: SET_TO_SERVER_TIME
    return w


class _Rpc:
    def __init__(self, uid: int, gid: int) -> None:
        self.uid, self.gid = uid, gid
        self.xid = random.randrange(1, 1 << 30)
        self.reader: asyncio.StreamReader | None = None
        self.writer: asyncio.StreamWriter | None = None

    async def open(self, host: str, port: int) -> None:
        sock = await asyncio.to_thread(_connect_low, host, port)
        self.reader, self.writer = await asyncio.open_connection(sock=sock)

    async def close(self) -> None:
        if self.writer is not None:
            self.writer.close()
            try:
                await self.writer.wait_closed()
            except Exception:  # noqa: BLE001
                pass
            self.writer = None

    async def call(self, prog: int, vers: int, proc: int, args: bytes = b"") -> Reader:
        if self.writer is None or self.reader is None:
            raise ExternError("unreachable")
        self.xid = (self.xid + 1) & 0xFFFFFFFF
        cred = (Writer().u32(0).string("platform").u32(self.uid).u32(self.gid).u32(1)
                .u32(self.gid).bytes())  # fmt: skip
        msg = (Writer().u32(self.xid).u32(0).u32(2).u32(prog).u32(vers).u32(proc)
               .u32(1).opaque(cred).u32(0).opaque(b"").raw(args).bytes())  # fmt: skip
        self.writer.write(struct.pack(">I", 0x80000000 | len(msg)) + msg)
        await self.writer.drain()
        data = b""
        while True:
            head = await asyncio.wait_for(self.reader.readexactly(4), TIMEOUT)
            mark = struct.unpack(">I", head)[0]
            data += await asyncio.wait_for(self.reader.readexactly(mark & 0x7FFFFFFF), TIMEOUT)
            if mark & 0x80000000:
                break
        r = Reader(data)
        if r.u32() != self.xid or r.u32() != 1:
            raise ExternError("server", "rpc")
        if r.u32() != 0:  # MSG_DENIED: meestal AUTH_ERROR
            raise ExternError("denied", "rpc geweigerd")
        r.u32()
        r.opaque()
        accept = r.u32()
        if accept != 0:
            raise ExternError("unsupported" if accept in (1, 2, 3) else "server", f"rpc {accept}")
        return r


def _connect_low(host: str, port: int) -> socket.socket:
    """Een TCP-verbinding, liefst vanaf een poort onder 1024 (zie boven)."""
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    family, _, _, _, addr = infos[0]
    last: OSError | None = None
    for low in [*random.sample(range(600, 1024), 8), 0]:
        s = socket.socket(family, socket.SOCK_STREAM)
        s.settimeout(TIMEOUT)
        try:
            if low:
                s.bind(("", low))
            s.connect(addr)
            s.setblocking(False)
            return s
        except PermissionError:
            s.close()
            continue
        except OSError as e:
            s.close()
            last = e
            if low and e.errno in (errno.EADDRINUSE, errno.EACCES):
                continue
            if low:
                continue
            raise ExternError("unreachable", type(e).__name__) from None
    raise ExternError("unreachable", type(last).__name__ if last else "")


class NfsBackend(Backend):
    def __init__(self, host: str, port: int, export: str, uid: int = 1000, gid: int = 1000):
        self.host, self.port = host, port or 2049
        self.export = "/" + export.strip("/") if export.strip("/") else "/"
        self.uid, self.gid = uid, gid
        self.rpc = _Rpc(uid, gid)
        self.root = b""
        self._handles: dict[str, bytes] = {}
        self._lock = asyncio.Lock()

    async def _pmap(self, prog: int) -> int:
        rpc = _Rpc(self.uid, self.gid)
        try:
            await rpc.open(self.host, 111)
            r = await rpc.call(PMAP_PROG, 2, 3, Writer().u32(prog).u32(3).u32(6).u32(0).bytes())
            return r.u32()
        except (ExternError, OSError, TimeoutError, Garbage, asyncio.IncompleteReadError):
            return 0
        finally:
            await rpc.close()

    async def connect(self) -> None:
        try:
            mount_port = await self._pmap(MOUNT_PROG) or self.port
            mount = _Rpc(self.uid, self.gid)
            await mount.open(self.host, mount_port)
            try:
                r = await mount.call(MOUNT_PROG, 3, 1, Writer().string(self.export).bytes())
                status = r.u32()
                if status != 0:
                    raise _fail(status)
                self.root = r.opaque(64)
            finally:
                await mount.close()
            await self.rpc.open(self.host, self.port)
        except (OSError, TimeoutError, asyncio.IncompleteReadError, Garbage) as e:
            await self.close()
            raise ExternError("unreachable", type(e).__name__) from None
        self._handles = {"/": self.root}

    async def close(self) -> None:
        await self.rpc.close()

    async def _nfs(self, proc: int, args: Writer) -> Reader:
        try:
            return await self.rpc.call(NFS_PROG, 3, proc, args.bytes())
        except (OSError, TimeoutError, asyncio.IncompleteReadError, Garbage) as e:
            raise ExternError("unreachable", type(e).__name__) from None

    async def _lookup(self, path: str) -> bytes:
        if path in self._handles:
            return self._handles[path]
        parent, name = posixpath.split(path)
        dir_fh = await self._lookup(parent or "/")
        r = await self._nfs(LOOKUP, Writer().opaque(dir_fh).string(name))
        status = r.u32()
        if status != NFS3_OK:
            raise _fail(status)
        fh = r.opaque(64)
        self._handles[path] = fh
        return fh

    async def _getattr(self, fh: bytes) -> tuple[bool, int, float]:
        r = await self._nfs(GETATTR, Writer().opaque(fh))
        status = r.u32()
        if status != NFS3_OK:
            raise _fail(status)
        return read_fattr(r)

    async def list(self, path: str) -> list[RemoteEntry]:
        async with self._lock:
            fh = await self._lookup(path)
            out: list[RemoteEntry] = []
            cookie, verf = 0, b"\0" * 8
            while True:
                r = await self._nfs(READDIRPLUS, Writer().opaque(fh).u64(cookie).fixed(verf)
                                    .u32(8192).u32(65536))  # fmt: skip
                status = r.u32()
                if status != NFS3_OK:
                    post_op_attr(r)
                    raise _fail(status)
                post_op_attr(r)
                verf = r.fixed(8)
                while r.boolean():
                    r.u64()
                    name = r.string(4096)
                    cookie = r.u64()
                    attr = post_op_attr(r)
                    child_fh = r.opaque(64) if r.boolean() else None
                    if name in (".", ".."):
                        continue
                    child = posixpath.join(path, name)
                    if child_fh:
                        self._handles[child] = child_fh
                    is_dir, size, mtime = attr or (False, 0, 0.0)
                    out.append(RemoteEntry(name, is_dir, 0 if is_dir else size,
                                           from_timestamp(mtime) if attr else None))  # fmt: skip
                if r.boolean():
                    return out

    async def stat(self, path: str) -> RemoteEntry:
        async with self._lock:
            is_dir, size, mtime = await self._getattr(await self._lookup(path))
            return RemoteEntry(posixpath.basename(path) or "/", is_dir, 0 if is_dir else size,
                               from_timestamp(mtime))  # fmt: skip

    async def read(self, path: str, offset: int = 0) -> AsyncIterator[bytes]:
        async with self._lock:
            fh = await self._lookup(path)
            is_dir, _, _ = await self._getattr(fh)
            if is_dir:
                raise ExternError("is_dir")
            pos = offset
            while True:
                r = await self._nfs(READ, Writer().opaque(fh).u64(pos).u32(IO))
                status = r.u32()
                post_op_attr(r)
                if status != NFS3_OK:
                    raise _fail(status)
                r.u32()
                eof = r.boolean()
                data = r.opaque(IO + 4096)
                if data:
                    pos += len(data)
                    yield data
                if eof or not data:
                    return

    async def _create(self, path: str, size_zero: bool = True) -> bytes:
        parent, name = posixpath.split(path)
        dir_fh = await self._lookup(parent or "/")
        w = Writer().opaque(dir_fh).string(name).u32(0)  # UNCHECKED: bestaand → leeg maken
        sattr(w, 0o644, 0 if size_zero else None)
        r = await self._nfs(CREATE, w)
        status = r.u32()
        if status != NFS3_OK:
            raise _fail(status)
        fh = r.opaque(64) if r.boolean() else None
        if fh is None:
            self._handles.pop(path, None)
            fh = await self._lookup(path)
        self._handles[path] = fh
        return fh

    async def write(self, path: str, src: Path) -> None:
        async with self._lock:
            fh = await self._create(path)
            pos = 0
            async for chunk in file_chunks(src, IO):
                args = Writer().opaque(fh).u64(pos).u32(len(chunk)).u32(0).opaque(chunk)
                r = await self._nfs(WRITE, args)
                status = r.u32()
                if status != NFS3_OK:
                    raise _fail(status)
                skip_wcc(r)
                pos += r.u32()
            r = await self._nfs(COMMIT, Writer().opaque(fh).u64(0).u32(0))
            status = r.u32()
            if status != NFS3_OK:
                raise _fail(status)

    async def mkdir(self, path: str) -> None:
        async with self._lock:
            parent, name = posixpath.split(path)
            dir_fh = await self._lookup(parent or "/")
            r = await self._nfs(MKDIR, sattr(Writer().opaque(dir_fh).string(name), 0o755))
            status = r.u32()
            if status != NFS3_OK:
                raise _fail(status)

    async def remove(self, path: str, is_dir: bool) -> None:
        async with self._lock:
            parent, name = posixpath.split(path)
            dir_fh = await self._lookup(parent or "/")
            r = await self._nfs(RMDIR if is_dir else REMOVE, Writer().opaque(dir_fh).string(name))
            status = r.u32()
            if status != NFS3_OK:
                raise _fail(status)
            self._forget(path)

    def _forget(self, path: str) -> None:
        for key in list(self._handles):
            if key == path or key.startswith(path.rstrip("/") + "/"):
                del self._handles[key]

    async def rename(self, old: str, new: str) -> None:
        async with self._lock:
            try:
                await self._lookup(new)
            except ExternError as e:
                if e.code != "not_found":
                    raise
            else:
                raise ExternError("exists")
            op, on = posixpath.split(old)
            np_, nn = posixpath.split(new)
            w = (Writer().opaque(await self._lookup(op or "/")).string(on)
                 .opaque(await self._lookup(np_ or "/")).string(nn))  # fmt: skip
            r = await self._nfs(RENAME, w)
            status = r.u32()
            if status != NFS3_OK:
                raise _fail(status)
            self._forget(old)
