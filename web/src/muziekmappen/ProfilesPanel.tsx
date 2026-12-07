// Muziek → Profielen (plugin muziekmappen, docs/muziekmappen.md): wie afspeellijsten op zijn
// profiel zette, en die lijsten. ?profiel= is het open profiel, ?lijst= de open lijst. Je ziet
// alleen nummers die je zelf mag lezen. Een lijst of alle lijsten in één keer downloaden (zip).

import { type JSX, useEffect, useState } from "react";
import { errorText, t } from "../i18n";
import { MUSIC_HOME } from "../media";
import type { PlaylistDetail } from "../media/types";
import { enqueueWithToast, LinkList, playlistMeta, TrackList, type TrackRow, usePlayingNode } from "../music/parts";
import { player } from "../music/player";
import { toQueue } from "../music/tracks";
import { useQueryParam } from "../router";
import { Button } from "../ui/Button";
import { EmptyState } from "../ui/EmptyState";
import { Skeleton } from "../ui/Spinner";
import { announce, toast } from "../ui/toast";
import { downloadZip, type Profile, type ProfileCard, profile, profileList, profiles } from "./api";
import "./muziekmappen.css";

function fail(e: unknown): void {
  toast(errorText(e), { kind: "error" });
}

function zip(ids: readonly string[], name: string): void {
  if (!ids.length) return;
  downloadZip(ids, name).then(() => announce(t("muziekmappen.zip")), fail);
}

function useLoad<T>(load: () => Promise<T>, key: string): { data: T | null; error: string | null } {
  const [state, setState] = useState<{ key: string; data: T | null; error: string | null }>({
    key: "",
    data: null,
    error: null,
  });
  useEffect(() => {
    let live = true;
    load().then(
      (data) => live && setState({ key, data, error: null }),
      (e) => live && setState({ key, data: null, error: errorText(e) }),
    );
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return state.key === key ? state : { data: null, error: null };
}

function List({ user, id, onBack }: { user: string; id: string; onBack(): void }): JSX.Element {
  const { data, error } = useLoad<PlaylistDetail>(() => profileList(user, id), `${user}/${id}`);
  const playing = usePlayingNode();
  if (error) return <p role="alert">{error}</p>;
  if (!data) return <Skeleton lines={4} />;
  const items = data.items;
  const rows: TrackRow[] = items.map((it, i) => ({ key: it.id, track: it.track, number: String(i + 1) }));
  const queue = () => items.map((it) => toQueue(it.track));
  return (
    <div className="mm-folder">
      <div className="music-toolbar">
        <Button icon="chevron-left" onClick={onBack}>
          {data.playlist.name}
        </Button>
        <Button variant="primary" icon="play" disabled={!rows.length} onClick={() => player.playItems(queue(), 0)}>
          {t("muziekmappen.folders.play")}
        </Button>
        <Button
          icon="download"
          disabled={!rows.length}
          onClick={() => zip(items.map((x) => x.node_id), data.playlist.name)}
          data-mm-download=""
        >
          {t("muziekmappen.list.download")}
        </Button>
      </div>
      <p className="muted">{playlistMeta(data.playlist)}</p>
      {rows.length ? (
        <TrackList
          rows={rows}
          label={t("music.tracks.label", { name: data.playlist.name })}
          playing={playing}
          onPlay={(i) => player.playItems(queue(), i)}
          menu={(i) => [
            {
              id: "queue",
              label: t("music.actions.queue"),
              icon: "list",
              onSelect: () => enqueueWithToast([toQueue(items[i].track)]),
            },
          ]}
        />
      ) : (
        <p className="muted">{t("muziekmappen.list.empty")}</p>
      )}
    </div>
  );
}

function OneProfile({ user, onBack }: { user: string; onBack(): void }): JSX.Element {
  const { data, error } = useLoad<Profile>(() => profile(user), user);
  const [busy, setBusy] = useState(false);
  if (error) return <p role="alert">{error}</p>;
  if (!data) return <Skeleton lines={3} />;
  const all = async () => {
    setBusy(true);
    try {
      const details = await Promise.all(data.playlists.map((p) => profileList(user, p.id)));
      zip([...new Set(details.flatMap((d) => d.items.map((x) => x.node_id)))], data.name);
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="mm-folder">
      <div className="music-toolbar">
        <Button icon="chevron-left" onClick={onBack}>
          {t("muziekmappen.profiles.back")}
        </Button>
        <Button icon="download" busy={busy} disabled={!data.playlists.length} onClick={() => void all()}>
          {t("muziekmappen.profiles.downloadAll")}
        </Button>
      </div>
      {data.playlists.length ? (
        <LinkList
          items={data.playlists}
          label={t("muziekmappen.profiles.lists", { name: data.name })}
          keyOf={(p) => p.id}
          hrefOf={(p) => `${MUSIC_HOME}?tab=profielen&profiel=${encodeURIComponent(user)}&lijst=${encodeURIComponent(p.id)}`}
          render={(p) => (
            <>
              <span className="music-list-title">{p.name}</span>
              <span className="muted">{playlistMeta(p)}</span>
            </>
          )}
        />
      ) : (
        <p className="muted">{t("muziekmappen.profiles.noLists")}</p>
      )}
    </div>
  );
}

export default function ProfilesPanel(): JSX.Element {
  const [user, setUser] = useQueryParam("profiel");
  const [list, setList] = useQueryParam("lijst");
  const { data, error } = useLoad<ProfileCard[]>(profiles, "all");
  if (user && list) return <List user={user} id={list} onBack={() => setList(null)} />;
  if (user) return <OneProfile user={user} onBack={() => setUser(null)} />;
  if (error) return <p role="alert">{error}</p>;
  if (!data) return <Skeleton lines={3} />;
  if (!data.length) {
    return (
      <EmptyState icon="user" title={t("muziekmappen.profiles.empty")}>
        <p>{t("muziekmappen.profiles.emptyText")}</p>
      </EmptyState>
    );
  }
  return (
    <LinkList
      items={data}
      label={t("muziekmappen.profiles.label")}
      keyOf={(p) => p.user_id}
      hrefOf={(p) => `${MUSIC_HOME}?tab=profielen&profiel=${encodeURIComponent(p.user_id)}`}
      render={(p) => (
        <>
          <span className="music-list-title">{p.me ? t("muziekmappen.profiles.me", { name: p.name }) : p.name}</span>
          <span className="muted">{t("muziekmappen.profiles.count", { n: p.playlists })}</span>
        </>
      )}
    />
  );
}
