"""De tabellen.

Opnamedatum (fase 3): een "zwevende" lokale tijd. Een foto zegt hoe laat de klok van de
camera stond, niet in welke tijdzone; die kloktijd bewaren we als UTC-tijd met dezelfde
cijfers (12:30 op de camera = 12:30 UTC in de kolom) en de web-app toont hem met
timeZone "UTC". Een tijd die echt UTC is (zoals creation_time van een video) zet de API eerst
om naar settings.timezone (zie app/photodate.py). Node.taken_day is dezelfde dag als
JJJJMMDD-getal, om zonder SQL-dialect per dag of maand te groeperen. GPS en locatie slaan we
in fase 3 nergens op; dat komt in fase 6.

Fase 6 (migratie 0010): node.num, mpath, dead en ftype houden triggers in SQLite bij
(app/search/schema.py). Ze staan hier als deferred met raiseload: een ORM-object kent ze niet
(de trigger schrijft ze na de INSERT), dus wie ze nodig heeft, vraagt ze met een eigen select.
Foto-gegevens over een plek, een persoon of tekst in een foto staan per node (Keuze 25a); wat
over de inhoud zelf gaat, per blob.
"""

import uuid
from datetime import UTC, date, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    FetchedValue,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    event,
    false,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.search.schema import FTYPE_SQL
from app.text import fold

# 64 bits op PostgreSQL (migratie 0013); op SQLite is INTEGER al 64 bits en blijft het schema
# zoals het was
BIGINT_PG = BigInteger().with_variant(Integer(), "sqlite")


def now() -> datetime:
    return datetime.now(UTC)


class User(Base):
    __tablename__ = "user"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), unique=True)
    display_name: Mapped[str] = mapped_column(String(100))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(16), default="user")  # admin, user, guest
    quota_bytes: Mapped[int] = mapped_column(BigInteger, default=0)  # 0 = onbeperkt
    root_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    # 2FA (TOTP): totp_secret is gezet zodra 2FA aan staat; totp_pending tijdens het instellen.
    # totp_last_step voorkomt dat dezelfde code twee keer werkt.
    totp_secret: Mapped[str | None] = mapped_column(String(64), nullable=True)
    totp_pending: Mapped[str | None] = mapped_column(String(64), nullable=True)
    totp_last_step: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    # Foute pogingen voor de tweede factor op rij, en tot wanneer de gebruiker daardoor
    # geblokkeerd is. Staat in de database, zodat een herstart de teller niet wist.
    totp_failures: Mapped[int] = mapped_column(default=0, server_default="0")
    totp_locked_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Taal van de web-app voor dit account ("nl" of "en"); None = wat het apparaat kiest
    locale: Mapped[str | None] = mapped_column(String(5), nullable=True)
    # Geblokkeerd door een beheerder: kan niets meer, ook niet met een uitgegeven token
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Gezet door `app.cli reset-account`: het wachtwoord is tijdelijk en werkt tot dit moment.
    # Zolang het gezet is, kan de gebruiker alleen zijn wachtwoord wijzigen (zie
    # security.current_user); daarna gaat het terug op None.
    password_temp_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class LoginGuard(Base):
    """Foute wachtwoorden op rij per account (BACKLOG punt 3), naast de limiet per IP. Vanaf
    app.loginguard.FREE fouten is het account even op slot, ook voor het juiste wachtwoord.
    Een eigen tabel (niet in user): een rij alleen voor wie ooit fout typte."""

    __tablename__ = "login_guard"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
    )
    failures: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SecurityEvent(Base):
    """Het beveiligingslog (BACKLOG punt 2): wie wanneer inlogde of het probeerde, en wat aan
    accounts, 2FA en publieke links veranderde. Bewust zonder foreign keys: een rij blijft als
    het account weg is. Alleen via app.securitylog.record; ouder dan KEEP gaat weg."""

    __tablename__ = "security_event"
    __table_args__ = (Index("ix_security_event_at", "at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    kind: Mapped[str] = mapped_column(String(32))
    # Over wie het gaat, en wie het deed (een beheerder; None = de gebruiker zelf of niemand)
    user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True, index=True)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    # Het e-mailadres zoals getypt (ook als er geen account bij hoort), ingekort
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    detail: Mapped[str | None] = mapped_column(String(300), nullable=True)


class Passkey(Base):
    """Een passkey (WebAuthn) van een gebruiker (BACKLOG punt 8; app/webauthn.py). public_key is
    de sleutel als DER SubjectPublicKeyInfo, alg het COSE-algoritme (-7, -8 of -257)."""

    __tablename__ = "passkey"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), index=True
    )
    credential_id: Mapped[bytes] = mapped_column(LargeBinary(1023), unique=True)
    public_key: Mapped[bytes] = mapped_column(LargeBinary(2048))
    alg: Mapped[int] = mapped_column(Integer)
    sign_count: Mapped[int] = mapped_column(BigInteger, default=0)
    name: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Favorite(Base):
    """Een map of bestand dat een gebruiker als favoriet markeerde (BACKLOG punt 25). Alleen eigen
    mappen en bestanden; weg met de node of de gebruiker."""

    __tablename__ = "favorite"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
    )
    node_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("node.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Activity(Base):
    """Een regel van Activiteit (BACKLOG punt 32): wie wat deed met een map of bestand. Naam,
    map erboven en mpath van dat moment (de node kan later weg zijn: geen FK). Alleen via
    app.activity."""

    __tablename__ = "activity"
    __table_args__ = (
        Index("ix_activity_owner_at", "owner_id", "at"),
        Index("ix_activity_at", "at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    # De eigenaar van de node (wiens boom het is)
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    # Wie het deed; leeg bij een openbare link of het systeem (of als die gebruiker weg is)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )
    node_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    name: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(8))
    action: Mapped[str] = mapped_column(String(16))
    place: Mapped[str | None] = mapped_column(String(255), nullable=True)
    mpath: Mapped[str] = mapped_column(Text, default="")
    detail: Mapped[str | None] = mapped_column(String(255), nullable=True)


class Comment(Base):
    """Een opmerking onder een map of bestand (BACKLOG punt 33), voor wie het mag zien. Weg met
    de node; van een verwijderde gebruiker blijft de tekst staan zonder naam."""

    __tablename__ = "comment"
    __table_args__ = (Index("ix_comment_node_at", "node_id", "at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    node_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("node.id", ondelete="CASCADE"))
    author_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    text: Mapped[str] = mapped_column(Text)


class Notification(Base):
    """Een melding voor één gebruiker (BACKLOG punt 7): het belletje bovenaan. kind en params;
    de web-app maakt er de tekst van in de taal van de gebruiker. Alleen via app.notify.add."""

    __tablename__ = "notification"
    __table_args__ = (Index("ix_notification_user_at", "user_id", "at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    kind: Mapped[str] = mapped_column(String(24))
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    # Waar een klik naartoe gaat (een pad in de web-app), of niets
    link: Mapped[str | None] = mapped_column(String(500), nullable=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DavCollection(Base):
    """Een agenda (CalDAV) of adresboek (CardDAV) van een gebruiker (BACKLOG punt 11).
    seq: de teller voor sync-collection; elke wijziging aan een object zet hem één hoger."""

    __tablename__ = "dav_collection"
    __table_args__ = (
        UniqueConstraint("owner_id", "kind", "slug", name="uq_dav_collection_slug"),
        CheckConstraint("kind IN ('calendar', 'addressbook')", name="ck_dav_collection_kind"),
        Index("ix_dav_collection_feed_key", "feed_key", unique=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(12))
    slug: Mapped[str] = mapped_column(String(100))
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    color: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # Voor een agenda: welke onderdelen erin mogen (VEVENT,VTODO)
    components: Mapped[str] = mapped_column(String(64), default="VEVENT,VTODO")
    seq: Mapped[int] = mapped_column(Integer, default=0)
    # Een abonnement (BACKLOG punt 34): het iCal-adres; dan alleen lezen (app.subscriptions)
    source_url: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    refreshed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    refresh_error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # Zuinig verversen (BACKLOG punt 50): ETag, Last-Modified en sha-256 van de vorige keer
    source_etag: Mapped[str | None] = mapped_column(String(300), nullable=True)
    source_modified: Mapped[str | None] = mapped_column(String(100), nullable=True)
    source_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Hoe vaak een abonnement ververst, in minuten (0047); leeg = elk uur (subscriptions.EVERY)
    refresh_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Het geheime iCal-adres /ics/<login>/<slug>.ics?key=… (plugin agenda, 0042); leeg = geen
    feed_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class DavShare(Base):
    """Een agenda gedeeld met een gebruiker of een groep (BACKLOG punt 14), om te lezen (read)
    of ook te wijzigen (write). In CalDAV staat hij bij de ander als gedeeld-<id>; weg met de
    agenda, de gebruiker of de groep."""

    __tablename__ = "dav_share"
    __table_args__ = (
        UniqueConstraint("collection_id", "grantee_id", name="uq_dav_share_user"),
        UniqueConstraint("collection_id", "group_id", name="uq_dav_share_group"),
        CheckConstraint("permission IN ('read', 'write')", name="ck_dav_share_permission"),
        CheckConstraint(
            "(grantee_id IS NULL) <> (group_id IS NULL)", name="ck_dav_share_one_target"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    collection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("dav_collection.id", ondelete="CASCADE"), index=True
    )
    grantee_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), nullable=True, index=True
    )
    group_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user_group.id", ondelete="CASCADE"), nullable=True, index=True
    )
    permission: Mapped[str] = mapped_column(String(8))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class DavObject(Base):
    """Eén afspraak, taak (iCalendar) of contact (vCard) in een DavCollection, als tekst zoals
    de client hem stuurde. deleted: een grafsteen voor sync-collection (de client hoort dat hij
    weg is); seq: de stand van de collectie bij de laatste wijziging."""

    __tablename__ = "dav_object"
    __table_args__ = (
        UniqueConstraint("collection_id", "name", name="uq_dav_object_name"),
        Index("ix_dav_object_seq", "collection_id", "seq"),
        Index("ix_dav_object_starts", "starts_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    collection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("dav_collection.id", ondelete="CASCADE")
    )
    name: Mapped[str] = mapped_column(String(255))
    uid: Mapped[str | None] = mapped_column(String(255), nullable=True)
    component: Mapped[str | None] = mapped_column(String(16), nullable=True)
    etag: Mapped[str] = mapped_column(String(64))
    data: Mapped[str] = mapped_column(Text)
    size: Mapped[int] = mapped_column(Integer, default=0)
    # Voor de web-app: het begin en einde (afspraken) of de naam (contacten), uit de tekst
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    summary: Mapped[str | None] = mapped_column(String(300), nullable=True)
    seq: Mapped[int] = mapped_column(Integer, default=0)
    deleted: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    # Het begin waarvoor de herinnering al ging (app.reminders, BACKLOG punt 37)
    reminded_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AccountReset(Base):
    """Logboek van de resets met `app.cli reset-account`: één rij per reset. Bewust zonder
    foreign key, zodat de rij blijft als het account later verwijderd wordt."""

    __tablename__ = "account_reset"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)
    email: Mapped[str] = mapped_column(String(320))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Eerste aanmelding met het tijdelijke wachtwoord, en het moment dat de gebruiker er een
    # eigen wachtwoord voor in de plaats zette
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ResetRequest(Base):
    """Een openstaand verzoek van "Wachtwoord vergeten of kan niet inloggen?": de inlogpagina
    geeft een willekeurige code en bewaart hier alleen de sha256 ervan, met de ingevulde login.
    De beheerder geeft de code aan `app.cli reset-account`. Of het account bestaat, kijkt pas de
    CLI na: zo is het antwoord voor elke login hetzelfde, en kan niemand een code voor een
    willekeurige naam verzinnen."""

    __tablename__ = "reset_request"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    login: Mapped[str] = mapped_column(String(320))
    ip: Mapped[str] = mapped_column(String(45), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RecoveryCode(Base):
    """Eenmalige herstelcodes voor als de telefoon met de authenticator-app kwijt is."""

    __tablename__ = "recovery_code"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), index=True
    )
    code_hash: Mapped[str] = mapped_column(String(64))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Setting(Base):
    """Instellingen die je in /beheer aanpast, zoals het domein voor https."""

    __tablename__ = "setting"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class RefreshToken(Base):
    """Eén rij per uitgegeven refresh-token. Tokens van één login delen een family:
    wordt een al gebruikt token opnieuw aangeboden, dan wordt de hele family ingetrokken."""

    __tablename__ = "refresh_token"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    family: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    device: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Vanaf welk IP-adres dit token werd uitgegeven (voor het sessie-overzicht)
    ip: Mapped[str | None] = mapped_column(String(45), nullable=True)


class Blob(Base):
    """Inhoud, content-addressed op SHA-256: dezelfde inhoud staat maar één keer op disk."""

    __tablename__ = "blob"
    # ix_blob_ref_count: files.collect_garbage zoekt de blobs zonder verwijzing (0009)
    __table_args__ = (
        Index("ix_blob_pdf", "pdf_version"),
        Index("ix_blob_ref_count", "ref_count"),
    )

    sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    size: Mapped[int] = mapped_column(BigInteger)
    ref_count: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    # Soort volgens de inhoud zelf (niet de naam); None = nog niet bepaald
    mime: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # None = nog niet aan begonnen, pending, ready, none (geen preview mogelijk), failed
    preview: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # Wat de preview opleverde: afmetingen, eerste regels tekst, inhoud van een archief, ...
    # (en vanaf fase 3 onder "exif" camera, objectief en belichting; nooit GPS)
    preview_meta: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Opnamedatum uit de inhoud zelf (EXIF, metadata van een video), als zwevende lokale tijd
    taken_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Met welke versie van app/render_meta.py de metadata gelezen is (0 = nog niet)
    meta_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Met welke versie van de previews (previews.RENDER_VERSION) die gemaakt zijn
    render_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # De PDF van een kantoordocument via de document server (fase 4, Keuze 25):
    # None = nog niet aan begonnen, pending, ready, failed, none (DS kan het niet omzetten),
    # unsafe (de invoercontrole weigerde het, Keuze 23), ask (alleen als een ingelogde
    # gebruiker erom vraagt: een upload via een link, of groter dan office_auto_convert_bytes).
    pdf_state: Mapped[str | None] = mapped_column(String(8), nullable=True)
    # Met welke office.keys.PDF_VERSION de PDF gemaakt is (0 = geen); het adres van een
    # preview draagt hem mee (previews.url, deel v)
    pdf_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class Node(Base):
    """Een map of bestand in de boom. Prullenbak = deleted_at gezet."""

    __tablename__ = "node"
    __table_args__ = (
        Index("ix_node_parent_name", "parent_id", "name"),
        # De tijdlijn: per eigenaar op opnamedag
        Index("ix_node_owner_taken", "owner_id", "taken_day", "taken_at", "id"),
        Index("ix_node_blob", "blob_id"),
        # Een map in de volgorde van de lijst (in pagina's)
        Index("ix_node_parent_order", "parent_id", "kind", "search_name", "id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("node.id", ondelete="CASCADE"), nullable=True
    )
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(255))
    # file, dir of album. Een album staat buiten de boom (parent_id NULL, geen hoofdmap: die
    # vind je via User.root_id); wat erin zit, staat in album_item.
    kind: Mapped[str] = mapped_column(String(8))
    mime: Mapped[str | None] = mapped_column(String(255), nullable=True)
    size: Mapped[int] = mapped_column(BigInteger, default=0)
    blob_id: Mapped[str | None] = mapped_column(ForeignKey("blob.sha256"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    modified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # De naam zonder hoofdletters en accenten, om op te zoeken; volgt name vanzelf
    search_name: Mapped[str] = mapped_column(Text, default="", server_default="")
    # Alleen voor afbeeldingen en video's: de opnamedatum (zwevende lokale tijd, zie boven),
    # en anders de lastModified van de client of het uploadmoment. taken_day = JJJJMMDD.
    taken_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    taken_day: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Fase 6, door triggers bijgehouden (zie boven): het vaste nummer (de rowid in FTS), het
    # pad van nummers ('/1/7/42/'), of de node of een map erboven in de prullenbak ligt, en de
    # soort (mime.FTYPES). Nooit zelf schrijven.
    num: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        server_default=FetchedValue(),
        server_onupdate=FetchedValue(),
        deferred=True,
        deferred_raiseload=True,
    )
    mpath: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        server_default=FetchedValue(),
        server_onupdate=FetchedValue(),
        deferred=True,
        deferred_raiseload=True,
    )
    dead: Mapped[int] = mapped_column(
        Integer,
        server_default=text("0"),
        server_onupdate=FetchedValue(),
        deferred=True,
        deferred_raiseload=True,
    )
    ftype: Mapped[str | None] = mapped_column(
        Text, Computed(FTYPE_SQL, persisted=False), deferred=True, deferred_raiseload=True
    )

    # Geen RETURNING na een INSERT of UPDATE: dat gaf de waarden van vóór de AFTER-trigger
    __mapper_args__ = {"eager_defaults": False}

    @property
    def etag(self) -> str:
        return f'"{self.blob_id or self.id.hex}"'


class Upload(Base):
    """Een hervatbare upload (tus). Zolang hij loopt staan de bytes in uploads/<id> en is
    de grootte van dat bestand de offset."""

    __tablename__ = "upload"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    parent_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("node.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(255))
    conflict: Mapped[str] = mapped_column(String(8), default="rename")
    size: Mapped[int] = mapped_column(BigInteger)
    # Gezet zodra het bestand gemaakt is. De rij blijft tot hij verloopt, zodat een client
    # die het laatste antwoord miste nog kan opvragen welk bestand het werd.
    node_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    # owner_id is van wie het bestand wordt (en wiens quotum het kost): bij uploaden in een
    # gedeelde map de eigenaar van die map. created_by is wie uploadt; via een publieke
    # uploadlink is dat niemand, en dan is share_id die link.
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), nullable=True
    )
    share_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("share.id", ondelete="CASCADE"), nullable=True, index=True
    )
    # lastModified van het bestand bij de client (tus-metadata lastmodified), als die er was
    client_mtime: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


@event.listens_for(Node.name, "set")
def _search_name(target: Node, value: str | None, _old, _initiator) -> None:
    target.search_name = fold(value or "")


# Fase 6 (0010): het nummer, de submap als bereik op het pad, de prullenbak als bereik, en de
# levende nodes op datum en op soort (Keuze 4, 4a)
_LIVE = text("dead = 0")
Index("ix_node_num", Node.num, unique=True)
Index("ix_node_mpath", Node.mpath)
Index("ix_node_trash", Node.mpath, sqlite_where=text("deleted_at IS NOT NULL"))
Index("ix_node_live_mod", Node.modified_at.desc(), Node.num.desc(), sqlite_where=_LIVE)
Index(
    "ix_node_ftype_mod",
    Node.ftype,
    Node.modified_at.desc(),
    Node.num.desc(),
    sqlite_where=_LIVE,
)
Index("ix_node_owner_blob", Node.owner_id, Node.blob_id, sqlite_where=_LIVE)


class Version(Base):
    """Een eerdere inhoud van een bestand. Telt als verwijzing naar de blob (ref_count)."""

    __tablename__ = "version"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    node_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("node.id", ondelete="CASCADE"), index=True
    )
    blob_id: Mapped[str] = mapped_column(ForeignKey("blob.sha256"))
    size: Mapped[int] = mapped_column(BigInteger)
    # Wanneer deze inhoud gemaakt werd (modified_at van toen) en wanneer hij vervangen werd
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    replaced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    replaced_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )


class Group(Base):
    """Een groep gebruikers (beheerd op /beheer), om in één keer met iedereen erin te delen."""

    __tablename__ = "user_group"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class GroupMember(Base):
    __tablename__ = "group_member"

    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user_group.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), primary_key=True, index=True
    )


class Share(Base):
    """Een map of bestand gedeeld met precies één van: een gebruiker (grantee_id), een groep
    (group_id) of een publieke link (token)."""

    __tablename__ = "share"
    __table_args__ = (
        UniqueConstraint("node_id", "grantee_id"),
        Index("uq_share_node_group", "node_id", "group_id", unique=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    node_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("node.id", ondelete="CASCADE"), index=True
    )
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    grantee_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), nullable=True, index=True
    )
    group_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user_group.id", ondelete="CASCADE"), nullable=True, index=True
    )
    token: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    # Gebruiker of groep: read of write. Link: read of upload (alleen uploaden, niets zien).
    permission: Mapped[str] = mapped_column(String(8), default="read")
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    # Alleen voor links: een naam voor de eigenaar ("voor de fotograaf")
    label: Mapped[str | None] = mapped_column(String(100), nullable=True)


class Tag(Base):
    __tablename__ = "tag"
    __table_args__ = (UniqueConstraint("owner_id", "name"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(50))
    color: Mapped[str] = mapped_column(String(16), default="")


class NodeTag(Base):
    __tablename__ = "node_tag"

    node_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("node.id", ondelete="CASCADE"), primary_key=True
    )
    tag_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tag.id", ondelete="CASCADE"), primary_key=True, index=True
    )


class Job(Base):
    """Werk op de achtergrond (previews, later meer). Mislukt na max_attempts = failed:
    zichtbaar op /beheer en daar opnieuw te starten."""

    __tablename__ = "job"
    # jobs.claim: de eerste wachtende taak van deze soorten, op volgorde (0009)
    __table_args__ = (Index("ix_job_queue", "status", "type", "run_after", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    type: Mapped[str] = mapped_column(String(32), index=True)
    # Om dubbel werk te voorkomen, bijv. "preview:<sha256>"
    key: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    attempts: Mapped[int] = mapped_column(default=0)
    max_attempts: Mapped[int] = mapped_column(default=3)
    run_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Album(Base):
    """Wat een album meer heeft dan zijn Node (kind "album", buiten de boom): de beschrijving en
    de omslag. Delen gaat zoals bij een map, via een Share op de node."""

    __tablename__ = "album"

    id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("node.id", ondelete="CASCADE"), primary_key=True
    )
    description: Mapped[str] = mapped_column(Text, default="", server_default="")
    cover_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("node.id", ondelete="SET NULL"), nullable=True
    )


class AlbumItem(Base):
    """Een eigen foto of video in een album; er wordt niets gekopieerd."""

    __tablename__ = "album_item"
    __table_args__ = (Index("ix_album_item_node", "node_id"),)

    album_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("node.id", ondelete="CASCADE"), primary_key=True
    )
    node_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("node.id", ondelete="CASCADE"), primary_key=True
    )
    added_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    # Fase 6: 'hand' of 'rule' (een slim album, Z6); shared 0 = alleen de eigenaar ziet het
    # (een regel-item in een gedeeld album zonder share_new, Keuze 42)
    source: Mapped[str] = mapped_column(Text, default="hand", server_default="hand")
    shared: Mapped[int] = mapped_column(Integer, default=1, server_default="1")


class OfficeSession(Base):
    """Eén bewerksessie van een kantoordocument in de document server (fase 4, Keuze 14).
    De key is document.key van OnlyOffice: iedereen die tegelijk bewerkt, krijgt dezelfde.

    state: pending (een config uitgegeven, nog geen status 1), open (iemand verbonden),
    saving (de laatste is weg, wacht op de opslag), closed. Er is hooguit één niet-dichte
    sessie per bestand (ux_office_session_open). node_id gaat bij definitief verwijderen
    op NULL; de rij blijft, zodat een late callback en het herstel weten wat het was en
    niets schrijven (Keuze 19).

    Versies (Keuze 17): een opslag maakt een nieuwe versie als er sinds versioned_at
    version_minutes voorbij zijn, met hooguit 10 versies per sessie (versions_made); anders
    vervangt hij de vorige tussenstand van deze sessie (checkpoint, squash in place_file).
    blob_id en checkpoint houden geen verwijzing vast: ref_count blijft van bestanden en
    versies."""

    __tablename__ = "office_session"
    __table_args__ = (
        Index("ix_office_session_node", "node_id"),
        Index("ix_office_session_state", "state"),
        Index(
            "ux_office_session_open",
            "node_id",
            unique=True,
            sqlite_where=text("state <> 'closed' AND node_id IS NOT NULL"),
            postgresql_where=text("state <> 'closed' AND node_id IS NOT NULL"),
        ),
    )

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    node_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("node.id", ondelete="SET NULL"), nullable=True
    )
    owner_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )
    # De naam bij het openen (voor een herstelkopie en "Niet opgeslagen")
    name: Mapped[str] = mapped_column(String(255))
    file_type: Mapped[str] = mapped_column(String(8))  # docx | xlsx | pptx
    # De inhoud waar de key voor staat (na een tussentijdse opslag bijgewerkt)
    blob_id: Mapped[str] = mapped_column(String(64))
    # Wat deze sessie het laatst zelf opsloeg (squash)
    checkpoint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Laatste opslag van deze sessie die een versie maakte
    versioned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    versions_made: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Laatste opslag (voor het tussentijds opslaan, Keuze 18)
    saved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Hoogste merk dat is toegepast (Keuze 15; OnlyOffice: lastsave)
    applied_mark: Mapped[str | None] = mapped_column(String(40), nullable=True)
    state: Mapped[str] = mapped_column(String(8), default="pending", server_default="pending")
    # {ds_uid: user_id}: wie een config kreeg en nog recht heeft
    members: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    # [ds_uid]: eruit gezet (Keuze 20)
    banned: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    # [ds_uid] volgens de laatste status 1 of info
    connected: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    # no_writer | gone | no_room | too_large | owner_gone | error_status
    last_error: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # saved | no_changes | lost | copy | refused | gone
    closed_reason: Mapped[str | None] = mapped_column(String(16), nullable=True)
    node_name: Mapped[str] = mapped_column(String(64))  # settings.node_name
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    # Ook: sinds wanneer de sessie in 'saving' staat (Keuze 20)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# --- Media (fase 5, bouwontwerp §3.1) ------------------------------------------------------
#
# De analyse hangt aan de inhoud (media_probe, per sha): twee kopieën delen één probe, één
# keyframe-index, één set ondertitels en sprites. Het item en de voortgang hangen aan de node:
# een kopie in een andere map is een eigen item (Keuze 6). Waarden in het Engels, zoals de rest
# van het schema; de web-app vertaalt ze.


class MediaLibrary(Base):
    """Een map van de boom die een bibliotheek is (Keuze 1, 4). Wie de map mag lezen, ziet de
    bibliotheek. Weg met de eigenaar of de map (CASCADE); de bestanden blijven."""

    __tablename__ = "media_library"
    __table_args__ = (
        UniqueConstraint("root_id", name="uq_media_library_root"),
        Index("ix_media_library_owner", "owner_id"),
        CheckConstraint("copies IS NULL OR copies IN (1, 2, 3)", name="ck_media_library_copies"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    root_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("node.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(8))  # movies | shows | music | videos
    name: Mapped[str] = mapped_column(String(255))
    language: Mapped[str] = mapped_column(String(16), default="nl-NL", server_default="nl-NL")
    # Online opzoeken bij TMDB en MusicBrainz (Keuze 39)
    online: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # idle | queued | running | failed
    scan_state: Mapped[str] = mapped_column(String(8), default="idle", server_default="idle")
    scanned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    item_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    # Kopieën in het cluster (0019, app/blobsplit.py): 1, 2 of 3; None is de standaard van het
    # cluster (PLATFORM_BLOB_DEFAULT_COPIES). Alleen een beheerder zet het
    copies: Mapped[int | None] = mapped_column(Integer, nullable=True)


class MediaProbe(Base):
    """De analyse van één inhoud (Keuze 15), gemaakt door de worker. version is
    analysis.PROBE_VERSION: een hogere versie mag opnieuw proben. state: ready | failed.

    Per stap een eigen staat; een mislukte stap houdt de rest niet tegen (Keuze 14):
    - keyframes_state: none | ready | sparse (Cues met gaten > 20 s) | failed (Keuze 17);
      keyframes is zlib(varint-delta's in ms), hooguit 48 KB;
    - subs_state, trick_state, audio_state: none | pending | ready | failed | skip.
    truncated zegt wat de grens van 64 wegliet: {streams, chapters, attachments} (Keuze 12)."""

    __tablename__ = "media_probe"

    blob_sha: Mapped[str] = mapped_column(
        ForeignKey("blob.sha256", ondelete="CASCADE"), primary_key=True
    )
    version: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(8))
    # mp4 | mov | m4v | matroska | webm | avi | mpegts | m2ts | mp3 | flac | ogg | …
    container: Mapped[str | None] = mapped_column(String(32), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bit_rate: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # start_time van de bron (S, Keuze 22)
    start_ms: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    streams: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    chapters: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    tags: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    keyframes: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    keyframes_state: Mapped[str] = mapped_column(String(8), default="none", server_default="none")
    max_gop_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    subs_state: Mapped[str] = mapped_column(String(8), default="none", server_default="none")
    trick_state: Mapped[str] = mapped_column(String(8), default="none", server_default="none")
    # {interval, w, h, cols, rows, count} (Keuze 30)
    trick: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    audio_state: Mapped[str] = mapped_column(String(8), default="none", server_default="none")
    # {rate, samples, delay, padding, source} (Keuze 18)
    audio: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    truncated: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    error: Mapped[str | None] = mapped_column(String(200), nullable=True)
    probed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class MediaShow(Base):
    """Een serie in een bibliotheek: de map van de serie (Keuze 8). match_state: local |
    matched | review | manual; candidates zijn de 5 beste bij review (Keuze 42)."""

    __tablename__ = "media_show"
    __table_args__ = (UniqueConstraint("library_id", "folder_id", name="uq_media_show_folder"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    library_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("media_library.id", ondelete="CASCADE")
    )
    folder_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("node.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(255))
    sort_title: Mapped[str] = mapped_column(String(255))
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    overview: Mapped[str | None] = mapped_column(Text, nullable=True)
    ids: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")  # {tmdb, imdb, tvdb}
    art: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    locked: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    match_state: Mapped[str] = mapped_column(String(8), default="local", server_default="local")
    candidates: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")


class MediaAlbum(Base):
    """Een album in een muziekbibliotheek. key is de genormaliseerde albumartiest|titel
    (Keuze 37)."""

    __tablename__ = "media_album"
    __table_args__ = (UniqueConstraint("library_id", "key", name="uq_media_album_key"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    library_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("media_library.id", ondelete="CASCADE")
    )
    key: Mapped[str] = mapped_column(String(255))
    title: Mapped[str] = mapped_column(String(255))
    sort_title: Mapped[str] = mapped_column(String(255))
    album_artist: Mapped[str] = mapped_column(String(255))
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    compilation: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    mbid: Mapped[str | None] = mapped_column(String(36), nullable=True)
    art: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    match_state: Mapped[str] = mapped_column(String(8), default="local", server_default="local")
    track_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    duration_ms: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class ArrWanted(Base):
    """Fase 11: een film of serie die de app volgt (wat Radarr en Sonarr "monitored" noemen).
    De app zoekt hem (stap 3) voor de bibliotheek library_id met het kwaliteitsprofiel profile
    (een sleutel van arr.score.BUILTIN). seasons: de gevolgde seizoenen van een serie, of NULL
    voor alle. Weg met de bibliotheek (CASCADE); de bestanden blijven."""

    __tablename__ = "arr_wanted"
    __table_args__ = (
        UniqueConstraint("library_id", "kind", "tmdb_id", name="uq_arr_wanted_title"),
        CheckConstraint("kind IN ('movie', 'show')", name="ck_arr_wanted_kind"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    kind: Mapped[str] = mapped_column(String(8))
    tmdb_id: Mapped[int] = mapped_column(Integer)
    imdb_id: Mapped[str | None] = mapped_column(String(16), nullable=True)
    title: Mapped[str] = mapped_column(String(500))
    # De oorspronkelijke titel (de releases heten meestal zo, niet naar de Nederlandse titel)
    original_title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    runtime_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    library_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("media_library.id", ondelete="CASCADE"), index=True
    )
    profile: Mapped[str] = mapped_column(String(32), default="hd-1080p")
    seasons: Mapped[list | None] = mapped_column(JSON, nullable=True)
    monitored: Mapped[bool] = mapped_column(Boolean, default=True)
    added_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    # Wanneer de app hem laatst zocht (stap 3); NULL: nog nooit
    searched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ArrGrab(Base):
    """Fase 11, stap 3: een release die de app koos en aan qBittorrent gaf, met zijn staat.
    state: downloading | importing | imported | failed. Een mislukte (failed) staat op de zwarte
    lijst: dezelfde guid kiest de app voor deze titel nooit meer. qBittorrent kent hem aan de tag
    platform-<id>. season/episode: NULL voor een film; episode NULL bij een seizoenspakket."""

    __tablename__ = "arr_grab"
    __table_args__ = (
        CheckConstraint(
            "state IN ('downloading', 'importing', 'imported', 'failed')",
            name="ck_arr_grab_state",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    wanted_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("arr_wanted.id", ondelete="CASCADE"), index=True
    )
    season: Mapped[int | None] = mapped_column(Integer, nullable=True)
    episode: Mapped[int | None] = mapped_column(Integer, nullable=True)
    release: Mapped[str] = mapped_column(String(500))
    indexer: Mapped[str] = mapped_column(String(200))
    guid: Mapped[str] = mapped_column(String(1000))
    size: Mapped[int] = mapped_column(BigInteger, default=0)
    quality: Mapped[str] = mapped_column(String(32))
    state: Mapped[str] = mapped_column(String(16), default="downloading")
    reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ArrRequest(Base):
    """Fase 11, stap 6: een verzoek van een gezinslid om een film of serie. state: pending (wacht
    op een beheerder) | approved (de app volgt hem: wanted_id) | declined (reason) | available
    (het eerste bestand staat in de bibliotheek). Een beheerder, of iemand die vanzelf goedkeuring
    krijgt, slaat pending over."""

    __tablename__ = "arr_request"
    __table_args__ = (
        CheckConstraint(
            "state IN ('pending', 'approved', 'declined', 'available')",
            name="ck_arr_request_state",
        ),
        CheckConstraint("kind IN ('movie', 'show')", name="ck_arr_request_kind"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(8))
    tmdb_id: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(500))
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    seasons: Mapped[list | None] = mapped_column(JSON, nullable=True)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    state: Mapped[str] = mapped_column(String(10), default="pending")
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    wanted_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("arr_wanted.id", ondelete="SET NULL"), nullable=True
    )
    decided_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ArrCleanup(Base):
    """Fase 11, stap 8: een film of serie die volgens de opruimregels weg mag (app.arr.cleanup).
    Eerst op de lijst "binnenkort weg" tot due_at; kept: een beheerder hield hem tegen (blijft
    dan altijd staan); done_at: naar de prullenbak gegaan. kind: movie (target = node van de
    film) | show (target = id van de serie)."""

    __tablename__ = "arr_cleanup"
    __table_args__ = (UniqueConstraint("kind", "target_id", name="uq_arr_cleanup_target"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    kind: Mapped[str] = mapped_column(String(8))
    target_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    library_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("media_library.id", ondelete="CASCADE")
    )
    title: Mapped[str] = mapped_column(String(255))
    reason: Mapped[str] = mapped_column(String(32))
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    kept: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ArrUpscale(Base):
    """Fase 11, stap 5c: een video of foto die de upscaler (eigen container op de node met de RTX
    3060 Ti) vooraf met AI vergroot. state: queued | running | done | failed | cancelled.
    segments_*: stukken van 30 s (de upscaler meldt ze; hervatten gaat per stuk).
    result_node_id: de tweede versie naast het origineel ("<naam> - AI 4K.mkv")."""

    __tablename__ = "arr_upscale"
    __table_args__ = (
        CheckConstraint(
            "state IN ('queued', 'running', 'done', 'failed', 'cancelled')",
            name="ck_arr_upscale_state",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    node_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("node.id", ondelete="CASCADE"), index=True
    )
    state: Mapped[str] = mapped_column(String(10), default="queued")
    scale: Mapped[int] = mapped_column(Integer, default=2)
    segments_done: Mapped[int] = mapped_column(Integer, default=0)
    segments_total: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    result_node_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("node.id", ondelete="SET NULL"), nullable=True
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # 0038: "video" of "image" (een foto), en het model: "natuurlijk" of "animatie"
    kind: Mapped[str] = mapped_column(String(10), default="video", server_default="video")
    preset: Mapped[str] = mapped_column(String(20), default="animatie", server_default="animatie")


class ArrWhisper(Base):
    """Automatische ondertitels met Whisper: een video die de ondertitelaar (eigen container op
    de node met de RTX 3060 Ti, naast de upscaler) uitschrijft. state: queued | running | done |
    failed | cancelled. chunks_*: stukken audio van 5 minuten (hervatten per stuk). language: wat
    gevraagd is ("auto" of een code als "nl"); detected: wat Whisper hoorde. task: transcribe (in
    de gesproken taal) of translate (naar het Engels). result_node_id: de .srt naast de video."""

    __tablename__ = "arr_whisper"
    __table_args__ = (
        CheckConstraint(
            "state IN ('queued', 'running', 'done', 'failed', 'cancelled')",
            name="ck_arr_whisper_state",
        ),
        CheckConstraint("task IN ('transcribe', 'translate')", name="ck_arr_whisper_task"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    node_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("node.id", ondelete="CASCADE"), index=True
    )
    state: Mapped[str] = mapped_column(String(10), default="queued")
    task: Mapped[str] = mapped_column(String(10), default="transcribe")
    language: Mapped[str] = mapped_column(String(8), default="auto")
    detected: Mapped[str | None] = mapped_column(String(8), nullable=True)
    chunks_done: Mapped[int] = mapped_column(Integer, default=0)
    chunks_total: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    result_node_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("node.id", ondelete="SET NULL"), nullable=True
    )
    # Automatisch in de rij gezet (instelling "auto"), of door een beheerder
    auto: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ArrSubtitle(Base):
    """Fase 11, stap 4: per video en taal wat OpenSubtitles opleverde. state: found (gezet als
    los bestand naast de video, sub_node_id) | none (niets gevonden; opnieuw na een tijd, die
    groeit met tries). lang zoals OpenSubtitles hem kent (nl, en, pt-br)."""

    __tablename__ = "arr_subtitle"
    __table_args__ = (CheckConstraint("state IN ('found', 'none')", name="ck_arr_subtitle_state"),)

    node_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("node.id", ondelete="CASCADE"), primary_key=True
    )
    lang: Mapped[str] = mapped_column(String(8), primary_key=True)
    state: Mapped[str] = mapped_column(String(8))
    tries: Mapped[int] = mapped_column(Integer, default=0)
    tried_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    file_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    release: Mapped[str | None] = mapped_column(String(200), nullable=True)
    sub_node_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("node.id", ondelete="SET NULL"), nullable=True
    )


class SubOffset(Base):
    """Fase 11, stap 4: de timing van een ondertitel die een gebruiker verschoof, per video en
    ondertitel (het id uit de sessie, e<index> of x<i>, met zijn label: verandert de lijst, dan
    past het label niet meer en geldt de verschuiving niet). offset_ms > 0: later tonen."""

    __tablename__ = "media_sub_offset"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
    )
    node_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("node.id", ondelete="CASCADE"), primary_key=True
    )
    sub_id: Mapped[str] = mapped_column(String(8), primary_key=True)
    label: Mapped[str] = mapped_column(String(255))
    offset_ms: Mapped[int] = mapped_column(Integer)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class MediaProfile(Base):
    """Fase 11, stap 7: een profiel binnen een account (wie kijkt: eigen voortgang en gezien).
    id "" is het account zelf (alleen een rij als er een pincode of leeftijdsgrens op staat);
    een ander profiel heeft een uuid als tekst (playback_state.profile). max_age: het
    kinderslot (de hoogste kijkwijzer die mag; NULL = alles). pin_hash: argon2 van de pincode."""

    __tablename__ = "media_profile"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(40))
    max_age: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pin_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class MediaIntro(Base):
    """Fase 11, stap 7: de intro van een aflevering (app.media.intro), per inhoud (blob): een
    ander bestand wordt opnieuw bekeken. start_ms/end_ms NULL: geen intro gevonden."""

    __tablename__ = "media_intro"

    blob_sha: Mapped[str] = mapped_column(String(64), primary_key=True)
    start_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    end_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class MediaFacts(Base):
    """Fase 11, stap 7: wat TMDB over een film of serie weet en de bibliotheek niet bewaart: de
    collectie (alle delen van een filmreeks) en de kijkwijzer (age: de minimumleeftijd, 0 =
    alle leeftijden; NULL = onbekend). Per TMDB-id, zodat twee kopieën het één keer vragen.
    kind: movie | tv. fetched_at: na 30 dagen opnieuw."""

    __tablename__ = "media_facts"
    __table_args__ = (Index("ix_media_facts_collection", "collection_id"),)

    kind: Mapped[str] = mapped_column(String(8), primary_key=True)
    tmdb_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    collection_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    collection_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    age: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class MediaItem(Base):
    """Eén bestand in een bibliotheek (per node). kind: movie | episode | track | video |
    extra; extra: trailer | featurette | deleted | behind | sample | other, met parent_id de
    film. present 0 = in de prullenbak: zo blijft een lijst één index-scan (Keuze 5).
    season is NULL bij absolute nummering (Keuze 7, 8). source: name | nfo | tags | provider.
    locked: velden die een gebruiker zelf zette en die niets meer overschrijft."""

    __tablename__ = "media_item"
    __table_args__ = (
        Index("ix_media_item_lib", "library_id", "present", "kind", "sort_title"),
        Index("ix_media_item_added", "library_id", "present", "added_at"),
        Index("ix_media_item_show", "show_id", "season", "episode"),
        Index("ix_media_item_album", "album_id", "disc", "track"),
        Index("ix_media_item_parent", "parent_id"),
    )

    node_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("node.id", ondelete="CASCADE"), primary_key=True
    )
    library_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("media_library.id", ondelete="CASCADE")
    )
    kind: Mapped[str] = mapped_column(String(8))
    extra: Mapped[str | None] = mapped_column(String(12), nullable=True)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("media_item.node_id", ondelete="SET NULL"), nullable=True
    )
    present: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    title: Mapped[str] = mapped_column(String(255))
    sort_title: Mapped[str] = mapped_column(String(255))
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    show_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("media_show.id", ondelete="SET NULL"), nullable=True
    )
    season: Mapped[int | None] = mapped_column(Integer, nullable=True)
    episode: Mapped[int | None] = mapped_column(Integer, nullable=True)
    episode_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    absolute: Mapped[int | None] = mapped_column(Integer, nullable=True)
    aired: Mapped[date | None] = mapped_column(Date, nullable=True)
    album_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("media_album.id", ondelete="SET NULL"), nullable=True
    )
    disc: Mapped[int | None] = mapped_column(Integer, nullable=True)
    track: Mapped[int | None] = mapped_column(Integer, nullable=True)
    artist: Mapped[str | None] = mapped_column(String(255), nullable=True)
    part: Mapped[int | None] = mapped_column(Integer, nullable=True)
    edition: Mapped[str | None] = mapped_column(String(64), nullable=True)
    overview: Mapped[str | None] = mapped_column(Text, nullable=True)
    ids: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    # {poster: {node} | {art}, backdrop: …}
    art: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    # Externe ondertitels: [{node, lang, forced, sdh, default}]
    subs: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    source: Mapped[str] = mapped_column(String(8), default="name", server_default="name")
    confidence: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    # NAMES_VERSION bij het laatste ontleden (Keuze 7)
    names_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    locked: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    match_state: Mapped[str] = mapped_column(String(8), default="local", server_default="local")
    candidates: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class PlaybackState(Base):
    """De voortgang per gebruiker, profiel en bestand (Keuze 36). profile is in fase 5 altijd
    '' (Vraag 6). blob_sha zonder FK: alleen om een vervangen bestand te zien. origin en seq:
    het tabblad of apparaat van de laatste stand en zijn laatste volgnummer, zodat een late tik
    niets terugzet."""

    __tablename__ = "playback_state"
    __table_args__ = (Index("ix_playback_recent", "user_id", "profile", "watched", "updated_at"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
    )
    profile: Mapped[str] = mapped_column(
        String(36), primary_key=True, default="", server_default=""
    )
    node_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("node.id", ondelete="CASCADE"), primary_key=True
    )
    position_ms: Mapped[int] = mapped_column(BIGINT_PG, default=0, server_default="0")
    duration_ms: Mapped[int] = mapped_column(BIGINT_PG, default=0, server_default="0")
    watched: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    play_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    audio: Mapped[int | None] = mapped_column(Integer, nullable=True)
    subtitle: Mapped[str | None] = mapped_column(String(48), nullable=True)
    blob_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    origin: Mapped[str | None] = mapped_column(String(36), nullable=True)
    seq: Mapped[int] = mapped_column(BIGINT_PG, default=0, server_default="0")
    # started_at van de sessie van de laatste stand
    play_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # De laatste overgang naar gezien of end
    watched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class MediaPlaylist(Base):
    """Een afspeellijst, alleen van de eigenaar (M9)."""

    __tablename__ = "media_playlist"
    __table_args__ = (Index("ix_media_playlist_owner", "owner_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class MediaPlaylistItem(Base):
    """Een regel van een afspeellijst; weg met het bestand (CASCADE)."""

    __tablename__ = "media_playlist_item"
    __table_args__ = (Index("ix_media_playlist_item", "playlist_id", "position"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    playlist_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("media_playlist.id", ondelete="CASCADE")
    )
    node_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("node.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


# --- Fase 6: zoeken en foto's (migratie 0010, bouwontwerp §3.1) ----------------------------


class SearchSeq(Base):
    """De teller voor node.num (één rij, id = 1); node_ai neemt het volgende nummer."""

    __tablename__ = "search_seq"
    __table_args__ = (CheckConstraint("id = 1"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    next: Mapped[int] = mapped_column(Integer)


class SearchState(Base):
    """De stand van een herbouw in stukken (één rij, id = 1). cursor NULL: geen herbouw; anders
    is FTS gevuld tot en met dit num, en schrijven de triggers alleen daaronder (Keuze 12)."""

    __tablename__ = "search_state"
    __table_args__ = (CheckConstraint("id = 1"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    cursor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    started_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    what: Mapped[str | None] = mapped_column(Text, nullable=True)


class BlobText(Base):
    """De tekst van een inhoud (Z2). Alleen via analysis.write_text(): een gewone INSERT na een
    SELECT, of een UPDATE; nooit INSERT OR REPLACE (de triggers houden FTS gelijk)."""

    __tablename__ = "blob_text"

    blob_sha: Mapped[str] = mapped_column(
        ForeignKey("blob.sha256", ondelete="CASCADE"), primary_key=True
    )
    body: Mapped[str] = mapped_column(Text, default="", server_default="")
    ocr: Mapped[str] = mapped_column(Text, default="", server_default="")
    meta: Mapped[str] = mapped_column(Text, default="", server_default="")
    truncated: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class OcrPage(Base):
    """De woorden van één pagina met hun plek (X1): words is zlib van JSON [[t, x, y, w, h]]."""

    __tablename__ = "ocr_page"

    blob_sha: Mapped[str] = mapped_column(
        ForeignKey("blob.sha256", ondelete="CASCADE"), primary_key=True
    )
    page: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    angle: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    words: Mapped[bytes] = mapped_column(LargeBinary)


class Analysis(Base):
    """Eén stap van de analyse per inhoud (Z2): text, hash of ocr (analysis.Step). state:
    wait, busy, done, none, skip, failed. owner_id: wie hem het eerst nodig had (voor de
    volgorde per gebruiker); weg met de gebruiker."""

    __tablename__ = "analysis"
    __table_args__ = (Index("ix_analysis_todo", "step", "state", "owner_id", "queued_at"),)

    blob_sha: Mapped[str] = mapped_column(
        ForeignKey("blob.sha256", ondelete="CASCADE"), primary_key=True
    )
    step: Mapped[str] = mapped_column(String(8), primary_key=True)
    version: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(8))
    tries: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    owner_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )
    queued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class BlobMeta(Base):
    """Camera en objectief van een inhoud (Z3), gevouwen; gps: 1, 0 of NULL (onbekend). Nooit
    de plek zelf: die staat per node in photo_geo."""

    __tablename__ = "blob_meta"
    __table_args__ = (Index("ix_blob_meta_camera", "camera"),)

    blob_sha: Mapped[str] = mapped_column(
        ForeignKey("blob.sha256", ondelete="CASCADE"), primary_key=True
    )
    camera: Mapped[str | None] = mapped_column(Text, nullable=True)
    lens: Mapped[str | None] = mapped_column(Text, nullable=True)
    gps: Mapped[int | None] = mapped_column(Integer, nullable=True)


class PhotoGeo(Base):
    """De plek van een foto, per node en alleen voor de eigenaar (Z3, Keuze 25a). x16 en y16:
    de tegel op zoom 16; place_id: in places.sqlite. source: exif, xmp of video.

    dead en taken_at zijn die van de node; triggers van 0010 houden ze bij (nooit zelf
    schrijven). Zo kan de kaart zonder join op node en blijft hij own_live (live.own_live_geo;
    review Z0, haalbaar F1 en F2). Een rij hoort bij een bestand van de eigenaar van de node."""

    __tablename__ = "photo_geo"
    __table_args__ = (
        # Dekkend voor de kaart: geen rij lezen per foto (review Z0, haalbaar F2)
        Index("ix_photo_geo_tile", "owner_id", "dead", "x16", "y16", "taken_at", "node_id"),
        Index("ix_photo_geo_place", "owner_id", "dead", "place_id"),
        Index("ix_photo_geo_country", "owner_id", "dead", "country"),
    )

    node_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("node.id", ondelete="CASCADE"), primary_key=True
    )
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    alt: Mapped[float | None] = mapped_column(Float, nullable=True)
    x16: Mapped[int] = mapped_column(Integer)
    y16: Mapped[int] = mapped_column(Integer)
    place_id: Mapped[int | None] = mapped_column(BIGINT_PG, nullable=True)
    country: Mapped[str | None] = mapped_column(String(2), nullable=True)
    admin1: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String(8))
    dead: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    taken_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BlobHash(Base):
    """De pHash van een inhoud (Z3): state ok, flat of none; phash 64 bits met teken; h0–h3 de
    vier stukken van 16 bits, om bijna-gelijke te vinden."""

    __tablename__ = "blob_hash"
    __table_args__ = (
        Index("ix_hash_0", "h0"),
        Index("ix_hash_1", "h1"),
        Index("ix_hash_2", "h2"),
        Index("ix_hash_3", "h3"),
    )

    blob_sha: Mapped[str] = mapped_column(
        ForeignKey("blob.sha256", ondelete="CASCADE"), primary_key=True
    )
    state: Mapped[str] = mapped_column(String(8))
    phash: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    h0: Mapped[int | None] = mapped_column(Integer, nullable=True)
    h1: Mapped[int | None] = mapped_column(Integer, nullable=True)
    h2: Mapped[int | None] = mapped_column(Integer, nullable=True)
    h3: Mapped[int | None] = mapped_column(Integer, nullable=True)
    version: Mapped[int] = mapped_column(Integer)


class DupPair(Base):
    """Twee inhouden die op elkaar lijken (Z3), a < b. level: zeker of lijkt."""

    __tablename__ = "dup_pair"
    __table_args__ = (
        CheckConstraint("a < b"),
        Index("ix_dup_b", "b"),
        {"sqlite_with_rowid": False},
    )

    a: Mapped[str] = mapped_column(ForeignKey("blob.sha256", ondelete="CASCADE"), primary_key=True)
    b: Mapped[str] = mapped_column(ForeignKey("blob.sha256", ondelete="CASCADE"), primary_key=True)
    dist: Mapped[int] = mapped_column(Integer)
    mad: Mapped[float] = mapped_column(Float)
    level: Mapped[str] = mapped_column(String(8))


class DupIgnore(Base):
    """Een groep duplicaten die een gebruiker niet meer wil zien; key = sha256 van de
    gesorteerde shas."""

    __tablename__ = "dup_ignore"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
    )
    key: Mapped[str] = mapped_column(String(64), primary_key=True)


class Person(Base):
    """Een persoon, alleen van de eigenaar (Z6)."""

    __tablename__ = "person"
    __table_args__ = (Index("ix_person_owner", "owner_id", "hidden", "search_name"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(Text)
    search_name: Mapped[str] = mapped_column(Text)
    hidden: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    cover_node: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("node.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class PhotoPerson(Base):
    """Een persoon op een foto, per node (Z6, S8); het kader is optioneel. source: hand of
    auto (X2)."""

    __tablename__ = "photo_person"
    __table_args__ = (
        Index("ix_pp_node", "node_id"),
        Index("ix_pp_owner", "owner_id", "person_id"),
    )

    person_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("person.id", ondelete="CASCADE"), primary_key=True
    )
    node_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("node.id", ondelete="CASCADE"), primary_key=True
    )
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    x: Mapped[float | None] = mapped_column(Float, nullable=True)
    y: Mapped[float | None] = mapped_column(Float, nullable=True)
    w: Mapped[float | None] = mapped_column(Float, nullable=True)
    h: Mapped[float | None] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(8), default="hand", server_default="hand")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class PhotoOcr(Base):
    """Tekst in een foto, per node en alleen voor de eigenaar (X1, S8). De triggers po_* houden
    FTS gelijk; nooit INSERT OR REPLACE."""

    __tablename__ = "photo_ocr"

    node_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("node.id", ondelete="CASCADE"), primary_key=True
    )
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    text: Mapped[str] = mapped_column(Text, default="", server_default="")
    words: Mapped[bytes] = mapped_column(LargeBinary)
    angle: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class PhotoPref(Base):
    """De foto-instellingen van een gebruiker (app/prefs.py); zonder rij gelden de
    standaarden van PHOTO_PREFS."""

    __tablename__ = "photo_pref"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
    )
    location: Mapped[str] = mapped_column(String(8), default="mij", server_default="mij")
    memories: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    ocr_photos: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    faces: Mapped[str] = mapped_column(String(8), default="uit", server_default="uit")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    # Zoeken op beeld (0012): aan of uit; NULL is de standaard uit PHOTO_PREFS (Vraag 11), zodat
    # een ander antwoord op die vraag alleen de code verandert, niet de tabel
    beeld: Mapped[str | None] = mapped_column(Text, nullable=True)


class MemoryHide(Base):
    """Een herinnering die iemand niet meer wil zien: kind day, folder of person."""

    __tablename__ = "memory_hide"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
    )
    kind: Mapped[str] = mapped_column(String(8), primary_key=True)
    ref: Mapped[str] = mapped_column(String(255), primary_key=True)


class AlbumRule(Base):
    """De regel van een slim album (Z6): rule is JSON (SearchParams zonder offset, limit en
    after). share_new 0: nieuwe regel-items zijn alleen voor de eigenaar (Keuze 42)."""

    __tablename__ = "album_rule"

    album_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("node.id", ondelete="CASCADE"), primary_key=True
    )
    rule: Mapped[str] = mapped_column(Text)
    share_new: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    refreshed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    code: Mapped[str | None] = mapped_column(String(32), nullable=True)


class AlbumSkip(Base):
    """Een foto die de eigenaar uit een slim album haalde: de regel zet hem er niet terug."""

    __tablename__ = "album_skip"

    album_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("node.id", ondelete="CASCADE"), primary_key=True
    )
    node_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("node.id", ondelete="CASCADE"), primary_key=True
    )


# --- Gezichten (0011) en zoeken op beeld (0012): bouwontwerp §3.1a ---------------------------
#
# De triggers van deze tabellen staan in app/search/schema.py (TRIGGERS_0011 en TRIGGERS_0012).
# Elke vraag op face doet een join met node en gebruikt own_live(n) (tests/search/
# test_own_live.py). De vectoren zijn biometrische gegevens: nooit in de API, een log, een
# gebeurtenis of een reservekopie (Keuze 64; backup.WIPE).


class Face(Base):
    """Een gezicht in een foto, per node en alleen voor de eigenaar (X2). x, y, w en h: 0–1,
    zoals getoond; px: de korte kant in de preview. vec: AES-GCM over 128 × float32 (Keuze 68),
    NULL is gewist. hidden = 1 is "niet tonen": vec, suggest_* en cluster zijn dan NULL, alleen
    het kader blijft, zodat een nieuwe scan hetzelfde gezicht niet terugbrengt. suggest_score
    gaat nooit naar buiten; suggest_why: sim of tag."""

    __tablename__ = "face"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    node_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("node.id", ondelete="CASCADE"))
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    x: Mapped[float] = mapped_column(Float)
    y: Mapped[float] = mapped_column(Float)
    w: Mapped[float] = mapped_column(Float)
    h: Mapped[float] = mapped_column(Float)
    score: Mapped[float] = mapped_column(Float)
    px: Mapped[int] = mapped_column(Integer)
    vec: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    version: Mapped[int] = mapped_column(Integer)
    cluster: Mapped[int | None] = mapped_column(Integer, nullable=True)
    suggest_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("person.id", ondelete="SET NULL"), nullable=True
    )
    suggest_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    suggest_why: Mapped[str | None] = mapped_column(Text, nullable=True)
    hidden: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FacePerson(Base):
    """Een oordeel over een gezicht en een persoon (X2): verdict ja of nee. Hooguit één ja per
    gezicht (ux_fp_ja)."""

    __tablename__ = "face_person"

    face_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("face.id", ondelete="CASCADE"), primary_key=True
    )
    person_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("person.id", ondelete="CASCADE"), primary_key=True
    )
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    verdict: Mapped[str] = mapped_column(String(8))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FaceScan(Base):
    """De scan van een foto op gezichten, per node (X2). state: wait, busy, done, skip of
    failed; prio: de datum van de tijdlijn (nieuwste eerst)."""

    __tablename__ = "face_scan"

    node_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("node.id", ondelete="CASCADE"), primary_key=True
    )
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    version: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(8))
    faces: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    tries: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    code: Mapped[str | None] = mapped_column(Text, nullable=True)
    prio: Mapped[str] = mapped_column(Text)
    queued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FaceOwner(Base):
    """Per eigenaar (X2): de laatste groepsronde (run), wanneer er gegroepeerd, voorgesteld,
    geoordeeld en geserveerd is, en of er een wisronde loopt (wiping)."""

    __tablename__ = "face_owner"

    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
    )
    run: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    grouped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    suggested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verdict_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    served_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    wiping: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class NodeOrigin(Base):
    """Wie een bestand uploadde (Keuze 69): created_by is NULL bij een upload via een link
    (via_link = 1), of als die gebruiker weg is. Een node zonder rij (van vóór 0011) telt als
    door de eigenaar zelf geüpload (Vraag 9). Alleen via app/origin.py."""

    __tablename__ = "node_origin"

    node_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("node.id", ondelete="CASCADE"), primary_key=True
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )
    via_link: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class BlobEmbed(Base):
    """De beeldvector van een inhoud (X3, Keuze 76): 768 × float16, L2-genormaliseerd. Een
    gewone rowid-tabel met een unieke index op blob_sha. Alleen via write_embed(); niet in de
    reservekopie."""

    __tablename__ = "blob_embed"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    blob_sha: Mapped[str] = mapped_column(ForeignKey("blob.sha256", ondelete="CASCADE"))
    model: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer)
    vec: Mapped[bytes] = mapped_column(LargeBinary)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class BeeldOwner(Base):
    """Het bestand per eigenaar voor zoeken op beeld (X3, Keuze 76). gen gaat omhoog bij elke
    wijziging die het bestand raakt (de triggers van 0012); de job maakt het opnieuw als
    gen > built_gen. built_at NULL: nog nooit gemaakt."""

    __tablename__ = "beeld_owner"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
    )
    gen: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    built_gen: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    built_rows: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    built_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# De indexen van 0011 en 0012; de SQL staat in app/search/schema.py (INDEXES_0011, INDEXES_0012)
_SHOWN = "hidden = 0"
Index("ix_face_node", Face.node_id)
Index(
    "ix_face_open",
    Face.owner_id,
    Face.suggest_id,
    Face.suggest_score.desc(),
    sqlite_where=text(f"suggest_id IS NOT NULL AND {_SHOWN}"),
)
Index(
    "ix_face_cluster",
    Face.owner_id,
    Face.cluster,
    sqlite_where=text(f"cluster IS NOT NULL AND {_SHOWN}"),
)
Index("ix_face_new", Face.owner_id, Face.created_at.desc(), sqlite_where=text(_SHOWN))
Index("ux_fp_ja", FacePerson.face_id, unique=True, sqlite_where=text("verdict = 'ja'"))
Index("ix_fp_person", FacePerson.owner_id, FacePerson.person_id, FacePerson.verdict)
Index("ix_face_scan_todo", FaceScan.state, FaceScan.owner_id, FaceScan.prio.desc())
Index("ux_blob_embed_sha", BlobEmbed.blob_sha, unique=True)


# --- Nextcloud-clients (0023): app-wachtwoorden en de inlogflow v2 ---------------------------


class AppPassword(Base):
    """Een gekoppeld apparaat (Nextcloud-client, rclone). Alleen de SHA-256 van het wachtwoord;
    dat wachtwoord ziet de gebruiker of de client één keer. Werkt alleen voor WebDAV en de
    Nextcloud-API's, niet voor /api/v1 (daar blijft 2FA gelden)."""

    __tablename__ = "app_password"
    __table_args__ = (Index("ix_app_password_user", "user_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class NcLoginFlow(Base):
    """Een lopende inlogflow v2: de client peilt met het poll-token, de browser opent de
    pagina met het login-token. Na goedkeuren staan login_name en secret (het nieuwe
    app-wachtwoord) klaar voor één peiling; daarna is de rij weg. Hooguit 20 minuten."""

    __tablename__ = "nc_login_flow"

    poll_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    login_hash: Mapped[str] = mapped_column(String(64), unique=True)
    client: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    login_name: Mapped[str | None] = mapped_column(String(320), nullable=True)
    secret: Mapped[str | None] = mapped_column(String(128), nullable=True)


class IptvChannel(Base):
    """Live tv (IPTV, migratie 0022): een kanaal uit de m3u van de beheerder. key is vast over
    een nieuwe lijst heen (een hash van naam en tvg-id, app/iptv/m3u.py): de favorieten hangen
    eraan. stream is het adres van de stroom, versleuteld (media.providers.secrets.seal, naam
    `iptv.stream`): het bevat meestal de logins van de aanbieder en gaat nooit naar buiten.
    logo is het adres van het logo (de app haalt het zelf, onder logo_key)."""

    __tablename__ = "iptv_channel"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    key: Mapped[str] = mapped_column(String(64), unique=True)
    position: Mapped[int] = mapped_column(Integer)
    number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    name: Mapped[str] = mapped_column(String(200))
    group_title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    xmltv_id: Mapped[str | None] = mapped_column(String(200), nullable=True, index=True)
    logo: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    logo_key: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    stream: Mapped[dict] = mapped_column(JSON)
    hidden: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class IptvProgramme(Base):
    """Live tv: één uitzending uit de gids (XMLTV), op het kanaal-id van de gids (xmltv_id,
    gelijk aan tvg-id in de m3u). Een nieuwe gids vervangt alles vanaf nu; wat voorbij is,
    gaat na een dag weg."""

    __tablename__ = "iptv_programme"
    __table_args__ = (Index("ix_iptv_programme_channel_start", "xmltv_id", "start"),)

    id: Mapped[int] = mapped_column(BIGINT_PG, primary_key=True, autoincrement=True)
    xmltv_id: Mapped[str] = mapped_column(String(200))
    start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    stop: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    title: Mapped[str] = mapped_column(String(500))
    subtitle: Mapped[str | None] = mapped_column(String(500), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    category: Mapped[str | None] = mapped_column(String(200), nullable=True)
    episode: Mapped[str | None] = mapped_column(String(100), nullable=True)


class IptvFavorite(Base):
    """Live tv: een favoriet kanaal van een gebruiker (op de vaste sleutel van het kanaal)."""

    __tablename__ = "iptv_favorite"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
    )
    channel_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SportActivity(Base):
    """Sport (vervangt Endurain): één activiteit uit een GPX- of TCX-bestand, alleen voor de
    eigenaar. De cijfers rekent app/sport/track.analyse uit de ruwe punten (track: pack.py, met
    zlib); het originele bestand staat erbij (source, met zlib), zodat je het terug kunt halen en
    een nieuwe versie van het filter alles opnieuw kan uitrekenen. source_sha: hetzelfde bestand
    twee keer importeren geeft geen tweede activiteit. day: de startdag in PLATFORM_TIMEZONE.
    preview: het spoor in hooguit 120 punten op 0–1000 ("x,y x,y ..."), voor de lijst.
    efforts: de beste tijden per afstand ({"5000": 1520.4}). ele_filter: het hoogtefilter aan
    (standaard) of uit voor deze activiteit.

    Sinds 0060: een activiteit zonder punten met een plek (points 0: zelf ingevoerd, of een FIT/TCX
    van binnen) heeft de cijfers van de gebruiker of van het bestand zelf; source_fmt "manual" =
    zonder bestand. calories: uit het bestand of zelf ingevuld. meta: wat een import meebracht
    (weer, de beschrijving, ...). ext_id: de activiteit in een andere app ("fittrackee:<id>"), zodat
    nog eens overnemen niets dubbel maakt."""

    __tablename__ = "sport_activity"
    __table_args__ = (
        UniqueConstraint("owner_id", "source_sha", name="uq_sport_activity_source"),
        Index("ix_sport_activity_owner_start", "owner_id", "start_at"),
        Index("ix_sport_activity_owner_ext", "owner_id", "ext_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(255))
    sport: Mapped[str] = mapped_column(String(8))
    start_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    day: Mapped[date | None] = mapped_column(Date, nullable=True)
    distance: Mapped[float] = mapped_column(Float, default=0.0)
    elapsed: Mapped[float] = mapped_column(Float, default=0.0)
    moving: Mapped[float] = mapped_column(Float, default=0.0)
    gain: Mapped[float] = mapped_column(Float, default=0.0)
    loss: Mapped[float] = mapped_column(Float, default=0.0)
    ele_min: Mapped[float | None] = mapped_column(Float, nullable=True)
    ele_max: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_speed: Mapped[float] = mapped_column(Float, default=0.0)
    avg_hr: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_hr: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_cad: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_power: Mapped[float | None] = mapped_column(Float, nullable=True)
    points: Mapped[int] = mapped_column(Integer, default=0)
    fixed: Mapped[int] = mapped_column(Integer, default=0)
    lat_min: Mapped[float] = mapped_column(Float, default=0.0)
    lon_min: Mapped[float] = mapped_column(Float, default=0.0)
    lat_max: Mapped[float] = mapped_column(Float, default=0.0)
    lon_max: Mapped[float] = mapped_column(Float, default=0.0)
    efforts: Mapped[dict] = mapped_column(JSON, default=dict)
    preview: Mapped[str] = mapped_column(Text, default="")
    ele_filter: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    notes: Mapped[str] = mapped_column(Text, default="", server_default="")
    track: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    source: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    source_name: Mapped[str] = mapped_column(String(255))
    source_fmt: Mapped[str] = mapped_column(String(8))
    source_sha: Mapped[str] = mapped_column(String(64))
    calories: Mapped[float | None] = mapped_column(Float, nullable=True)
    meta: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    ext_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class SportGear(Base):
    """Uitrusting van Sport (migratie 0061): schoenen, een fiets, ... met een kilometerteller. De
    totalen komen uit de gekoppelde activiteiten (sport_activity_gear); start_distance is wat er
    al op stond vóór Sport (meter). alert_distance: een melding als het totaal erover gaat (één
    keer; alerted_at). default_sports: nieuwe activiteiten van die sporten krijgen dit stuk
    vanzelf. Uit dienst (active false): blijft bij oude activiteiten, niet meer standaard.
    ext_id: het stuk in een andere app ("fittrackee:<id>")."""

    __tablename__ = "sport_gear"
    __table_args__ = (Index("ix_sport_gear_owner", "owner_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(16))
    notes: Mapped[str] = mapped_column(Text, default="", server_default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    start_distance: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    alert_distance: Mapped[float | None] = mapped_column(Float, nullable=True)
    alerted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    default_sports: Mapped[list] = mapped_column(JSON, default=list)
    ext_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class SportActivityGear(Base):
    """Welke uitrusting bij een activiteit hoorde (meerdere kan: schoenen en een fiets)."""

    __tablename__ = "sport_activity_gear"
    __table_args__ = (Index("ix_sport_activity_gear_gear", "gear_id"),)

    activity_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sport_activity.id", ondelete="CASCADE"), primary_key=True
    )
    gear_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sport_gear.id", ondelete="CASCADE"), primary_key=True
    )


class TorrentRequest(Base):
    """De pagina Torrents (migratie 0023): een gezinslid vraagt iets in eigen woorden (een film,
    serie, album of iets anders); een beheerder zoekt het en kiest een release. state: pending
    (wacht) | downloading (er loopt een download voor) | done (geïmporteerd) | declined (reason)."""

    __tablename__ = "torrent_request"
    __table_args__ = (
        CheckConstraint(
            "state IN ('pending', 'downloading', 'done', 'declined')",
            name="ck_torrent_request_state",
        ),
        CheckConstraint(
            "kind IN ('movie', 'show', 'music', 'other')", name="ck_torrent_request_kind"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(8))
    text: Mapped[str] = mapped_column(String(300))
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    state: Mapped[str] = mapped_column(String(12), default="pending")
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TorrentDownload(Base):
    """De pagina Torrents (migratie 0023): een release die een beheerder zelf koos uit de
    zoekresultaten van Prowlarr, met zijn staat. qBittorrent kent hem aan de tag hand-<id>.
    state: downloading | importing | imported | failed | stopped. Na het downloaden zet de app hem
    klaar in import/arr/<id>/ en verplaatst de import van fase 5 hem naar library_id; request_id:
    het verzoek waarvoor hij is (die persoon krijgt een melding)."""

    __tablename__ = "torrent_download"
    __table_args__ = (
        CheckConstraint(
            "state IN ('downloading', 'importing', 'imported', 'failed', 'stopped')",
            name="ck_torrent_download_state",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    release: Mapped[str] = mapped_column(String(500))
    indexer: Mapped[str] = mapped_column(String(200))
    size: Mapped[int] = mapped_column(BigInteger, default=0)
    library_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("media_library.id", ondelete="SET NULL"), nullable=True
    )
    # Of een gewone map in Bestanden (migratie 0043), in plaats van een bibliotheek
    folder_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    request_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("torrent_request.id", ondelete="SET NULL"), nullable=True, index=True
    )
    started_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )
    state: Mapped[str] = mapped_column(String(12), default="downloading")
    reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    staged: Mapped[str | None] = mapped_column(String(500), nullable=True)
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class NasUser(Base):
    """NAS-sync in twee richtingen (app/nassync.py): per gebruiker of zijn bestanden met een map
    op de NAS gesynct worden, en hoe de laatste ronde ging. held: waarom de sync stilstaat tot
    een beheerder bevestigt (te veel verwijderingen, de map op de NAS is weg); confirm: de
    volgende ronde mag dat toch doorvoeren (één keer)."""

    __tablename__ = "nas_user"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
    )
    folder: Mapped[str] = mapped_column(String(255))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_ok_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    held: Mapped[str | None] = mapped_column(Text, nullable=True)
    confirm: Mapped[bool] = mapped_column(Boolean, default=False)
    stats: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class NasEntry(Base):
    """Wat er na de vorige ronde aan beide kanten hetzelfde was, per pad (zoals op de NAS, met
    / ertussen): de basis om te zien wie wat veranderde. Een bestand: sha256 en grootte van de
    inhoud, mtime_ns op de NAS. node_id zonder foreign key: de node kan intussen weg zijn."""

    __tablename__ = "nas_entry"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
    )
    path: Mapped[str] = mapped_column(Text, primary_key=True)
    kind: Mapped[str] = mapped_column(String(4))  # file of dir
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    size: Mapped[int] = mapped_column(BigInteger, default=0)
    mtime_ns: Mapped[int] = mapped_column(BigInteger, default=0)
    node_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)


class NasMap(Base):
    """NAS-map (0040, app/nassync.py): een bibliotheek waarvan de bestanden op de NAS staan, in
    `<PLATFORM_NAS_DIR>/<folder>`. Eén kopie: de blob in het platform is een symlink naar het
    bestand op de NAS. Zonder rij blijft de bibliotheek in de blob-opslag (beide kunnen naast
    elkaar). held/confirm zoals NasUser."""

    __tablename__ = "nas_map"
    __table_args__ = (UniqueConstraint("folder", name="uq_nas_map_folder"),)

    library_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("media_library.id", ondelete="CASCADE"), primary_key=True
    )
    folder: Mapped[str] = mapped_column(String(255))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_ok_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    held: Mapped[str | None] = mapped_column(Text, nullable=True)
    confirm: Mapped[bool] = mapped_column(Boolean, default=False)
    stats: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class NasMapEntry(Base):
    """Zoals NasEntry, per bibliotheek met een NAS-map."""

    __tablename__ = "nas_map_entry"

    library_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("media_library.id", ondelete="CASCADE"), primary_key=True
    )
    path: Mapped[str] = mapped_column(Text, primary_key=True)
    kind: Mapped[str] = mapped_column(String(4))  # file of dir
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    size: Mapped[int] = mapped_column(BigInteger, default=0)
    mtime_ns: Mapped[int] = mapped_column(BigInteger, default=0)
    node_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)


class InsightSample(Base):
    """Een meetpunt van de plugin Inzichten (app/insights/meter.py): per minuut ("m") en per uur
    samengevat ("h"), per node ("*" = het hele platform). Ruwe punten blijven 48 uur, uren een
    jaar. Blijft bestaan als de plugin uit staat."""

    __tablename__ = "insight_sample"

    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    res: Mapped[str] = mapped_column(String(1), primary_key=True)
    node: Mapped[str] = mapped_column(String(64), primary_key=True)
    metric: Mapped[str] = mapped_column(String(32), primary_key=True)
    value: Mapped[float] = mapped_column(Float)


class InsightDashboard(Base):
    """Een eigen dashboard in Inzichten: naam en tegels (JSON, zie app/insights/dashboards.py).
    shared: de beheerder deelt het met iedereen (alleen lezen)."""

    __tablename__ = "insight_dashboard"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(100))
    shared: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    tiles: Mapped[list] = mapped_column(JSON, default=list)
    filters: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class VirusResult(Base):
    """De laatste virusscan van een inhoud (plugin virusscan, migratie 0044): van de ronde op de
    achtergrond of op aanvraag (rechtsklik). Blob = inhoud: alle bestanden met die inhoud delen
    hem. status: schoon, besmet, te_groot of fout."""

    __tablename__ = "virus_result"

    blob_sha: Mapped[str] = mapped_column(
        ForeignKey("blob.sha256", ondelete="CASCADE"), primary_key=True
    )
    status: Mapped[str] = mapped_column(String(12))
    signature: Mapped[str | None] = mapped_column(String(200), nullable=True)
    scanned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class NtfyMessage(Base):
    """Een bericht van een ntfy-server dat een gebruiker volgt (plugin ntfy-client, migratie 0045):
    de web-app als ntfy-app. sub_id: het abonnement (setting "ntfy_client"); server_id: de id
    die de ntfy-server gaf (uniek per abonnement, zo komt hetzelfde bericht nooit twee keer)."""

    __tablename__ = "ntfy_message"
    __table_args__ = (
        UniqueConstraint("user_id", "sub_id", "server_id", name="uq_ntfy_message_server_id"),
        Index("ix_ntfy_message_user_at", "user_id", "at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    sub_id: Mapped[str] = mapped_column(String(32))
    server_id: Mapped[str] = mapped_column(String(64))
    topic: Mapped[str] = mapped_column(String(128))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    message: Mapped[str] = mapped_column(Text, default="")
    priority: Mapped[int] = mapped_column(Integer, default=3)
    tags: Mapped[list] = mapped_column(JSON, default=list)
    click: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WebWatch(Base):
    """Een website die een gebruiker volgt (plugin websites, migratie 0046; vervangt
    changedetection.io). De server haalt hem elke `interval_min` minuten op en bewaart een
    snapshot (WebSnapshot) als de tekst veranderd is. filter: een CSS-selector of XPath (alleen dat
    deel van de pagina), ignore: regels met deze tekst tellen niet mee (één per regel)."""

    __tablename__ = "web_watch"
    __table_args__ = (
        Index("ix_web_watch_user", "user_id"),
        Index("ix_web_watch_next", "next_check_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    url: Mapped[str] = mapped_column(String(2000))
    title: Mapped[str] = mapped_column(String(300), default="")
    tag: Mapped[str] = mapped_column(String(100), default="")
    interval_min: Mapped[int] = mapped_column(Integer, default=60)
    filter: Mapped[str] = mapped_column(String(1000), default="")
    ignore: Mapped[str] = mapped_column(Text, default="")
    notify: Mapped[bool] = mapped_column(Boolean, default=True)
    paused: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    next_check_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WebSnapshot(Base):
    """De tekst van een gevolgde website op een moment (plugin websites, migratie 0046). Alleen
    bewaard als hij anders is dan de vorige (sha256 van de tekst)."""

    __tablename__ = "web_snapshot"
    __table_args__ = (Index("ix_web_snapshot_watch_at", "watch_id", "at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    watch_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("web_watch.id", ondelete="CASCADE"))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    sha256: Mapped[str] = mapped_column(String(64))
    text: Mapped[str] = mapped_column(Text, default="")


class Transfer(Base):
    """Een overdracht (plugin overdracht, migratie 0048, docs/overdracht.md): de Gokapi- of
    WeTransfer-vervanger. kind "send": bestanden in een map (folder_id) met een downloadlink;
    kind "receive": een ontvangstlink waarmee iemand zonder account bestanden in die map zet.
    De bestanden zijn gewone bestanden in Bestanden (Overdrachten/...): ontdubbeling, quotum,
    virusscan en previews komen zo vanzelf mee. Een ontvangstlink uploadt via een uploadlink
    (share_id) die alleen deze plugin kent; het token van die link gaat nooit naar buiten."""

    __tablename__ = "transfer"
    __table_args__ = (Index("ix_transfer_nas_login", "nas_login", unique=True),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), index=True
    )
    token: Mapped[str] = mapped_column(String(64), unique=True)
    kind: Mapped[str] = mapped_column(String(8))
    title: Mapped[str] = mapped_column(String(200))
    message: Mapped[str] = mapped_column(Text, default="")
    folder_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("node.id", ondelete="SET NULL"), nullable=True
    )
    share_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("share.id", ondelete="SET NULL"), nullable=True
    )
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # send: na zoveel downloads dicht (None = onbeperkt); downloads telt mee
    max_downloads: Mapped[int | None] = mapped_column(Integer, nullable=True)
    downloads: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # receive: hooguit zoveel bestanden en bytes in totaal (None = onbeperkt)
    max_files: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # Na afloop (verlopen of op) de map naar de prullenbak
    delete_files: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    # Een melding naar de eigenaar bij elke download of upload
    notify: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    # Wanneer hij dicht ging (verlopen of op); None = open
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Migratie 0066 (13-12, Gokapi/transfer.sh aanvullen). e2e: de inhoud en de namen zijn in de
    # browser versleuteld (AES-GCM); de sleutel staat alleen in het #-deel van de link. e2e_meta:
    # de versleutelde lijst met echte namen (base64), die alleen de browser kan lezen.
    e2e: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    e2e_meta: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Alleen vanaf deze IP-adressen of subnetten (één per regel of met komma's); "" = overal.
    # Voor NFS (geen wachtwoord) zijn dit ook de clients die de overdracht mogen koppelen.
    allowed_ips: Mapped[str] = mapped_column(Text, default="", server_default="")
    # De link werkt pas vanaf dit moment (embargo)
    available_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Hooguit zoveel KB/s per download (None = geen grens)
    rate_kbps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Wanneer de eigenaar de melding "verloopt morgen" kreeg
    reminded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Login voor SFTP, SMB en FTP (app/overdracht_nas.py): de gebruikersnaam, de argon2-hash van
    # het wachtwoord en de NT-hash voor SMB. None = niet via de NAS-protocollen.
    nas_login: Mapped[str | None] = mapped_column(String(64), nullable=True)
    nas_secret: Mapped[str | None] = mapped_column(String(255), nullable=True)
    nas_nt: Mapped[str | None] = mapped_column(String(64), nullable=True)


class TransferLink(Base):
    """Een eigen link per ontvanger van een overdracht (migratie 0066): een naam ("Piet") en een
    eigen maximum aantal downloads. Het maximum van de overdracht zelf telt ook."""

    __tablename__ = "transfer_link"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    transfer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("transfer.id", ondelete="CASCADE"), index=True
    )
    token: Mapped[str] = mapped_column(String(64), unique=True)
    label: Mapped[str] = mapped_column(String(100))
    max_downloads: Mapped[int | None] = mapped_column(Integer, nullable=True)
    downloads: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class TransferLog(Base):
    """Wat er met een overdracht gebeurde (plugin overdracht): openen, downloaden (telt of niet),
    uploaden, fout wachtwoord. Met tijd, IP en user-agent; weg met de overdracht."""

    __tablename__ = "transfer_log"
    __table_args__ = (Index("ix_transfer_log_transfer_at", "transfer_id", "at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    transfer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("transfer.id", ondelete="CASCADE"))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    event: Mapped[str] = mapped_column(String(16))
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    size: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    counted: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    ip: Mapped[str] = mapped_column(String(45), default="")
    user_agent: Mapped[str] = mapped_column(String(500), default="")
    # Migratie 0066: via welke link per ontvanger (None = de gewone link) en welk protocol
    # (web, direct, curl, sftp, smb, ftp, nfs)
    link_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    via: Mapped[str] = mapped_column(String(8), default="web", server_default="web")


class HomeItem(Base):
    """Iets van Thuis (plugins thuis-*, migratie 0049): een voertuig, plant, ding uit de
    inventaris, onderhoudstaak, vaste kost, recept, boodschap, document of meter. kind zegt welk;
    de velden staan in data (elke plugin kent zijn eigen velden, app/thuis/kinds.py). folder_id:
    de map in Bestanden met foto's en documenten. source: waar het vandaan kwam bij een import
    (bv. "lubelogger:3"), zodat opnieuw importeren niets dubbel zet."""

    __tablename__ = "home_item"
    __table_args__ = (Index("ix_home_item_user_kind", "user_id", "kind"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(24))
    title: Mapped[str] = mapped_column(String(300))
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    folder_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("node.id", ondelete="SET NULL"), nullable=True
    )
    archived: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    source: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class HomeLog(Base):
    """Wat er met iets van Thuis gebeurde (migratie 0049): tanken, onderhoud, water geven, een
    meterstand, … kind is de soort, value het getal dat telt (liters, kost, meterstand), data de
    rest."""

    __tablename__ = "home_log"
    __table_args__ = (Index("ix_home_log_item_at", "item_id", "at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    item_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("home_item.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(24))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    source: Mapped[str | None] = mapped_column(String(120), nullable=True)


class HomeReminder(Base):
    """Een herinnering van Thuis (migratie 0049): op `due` (min lead_days) een melding (belletje,
    ntfy, mail) en een afspraak in de agenda "Thuis". every + unit (day, week, month, year):
    daarna opnieuw; leeg = één keer. key: een vaste herinnering van een ding (bv. "keuring" van
    een voertuig, "water" van een plant), die de plugin zelf bijhoudt. notified_for: de datum
    waarvoor de melding al ging (één keer, ook in een cluster)."""

    __tablename__ = "home_reminder"
    __table_args__ = (
        Index("ix_home_reminder_user", "user_id"),
        Index("ix_home_reminder_due", "due"),
        Index("ix_home_reminder_item", "item_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    item_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("home_item.id", ondelete="CASCADE"), nullable=True
    )
    plugin: Mapped[str] = mapped_column(String(40))
    key: Mapped[str | None] = mapped_column(String(40), nullable=True)
    title: Mapped[str] = mapped_column(String(300))
    due: Mapped[date] = mapped_column(Date)
    every: Mapped[int | None] = mapped_column(Integer, nullable=True)
    unit: Mapped[str] = mapped_column(String(8), default="day", server_default="day")
    lead_days: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    notes: Mapped[str] = mapped_column(Text, default="", server_default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    notified_for: Mapped[date | None] = mapped_column(Date, nullable=True)
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class NetResult(Base):
    """Een uitslag van Netwerk testen (migratie 0049): kind "speed" (snelheidstest naar de
    server) of "site" (site-check), target het adres of de naam, data de meting."""

    __tablename__ = "net_result"
    __table_args__ = (Index("ix_net_result_user_kind_at", "user_id", "kind", "at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(16))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    target: Mapped[str] = mapped_column(String(500), default="")
    data: Mapped[dict] = mapped_column(JSON, default=dict)


class ChatRoom(Base):
    """Een gesprek van Gesprekken (plugin gesprekken, migratie 0050): kind "direct" (1-op-1,
    direct_key = de twee gebruikers-ids gesorteerd) of "group" (met een titel)."""

    __tablename__ = "chat_room"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    kind: Mapped[str] = mapped_column(String(8))
    title: Mapped[str] = mapped_column(String(120), default="", server_default="")
    direct_key: Mapped[str | None] = mapped_column(String(80), nullable=True, unique=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    # Het laatste bericht (voor de volgorde van de lijst)
    last_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ChatMember(Base):
    """Wie in een gesprek zit. read_id: tot welk bericht hij las; delivered_id: tot welk
    bericht een toestel van hem het al binnenkreeg (de vinkjes)."""

    __tablename__ = "chat_member"
    __table_args__ = (Index("ix_chat_member_user", "user_id"),)

    room_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("chat_room.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
    )
    role: Mapped[str] = mapped_column(String(8), default="member", server_default="member")
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    read_id: Mapped[int] = mapped_column(BIGINT_PG, default=0, server_default="0")
    delivered_id: Mapped[int] = mapped_column(BIGINT_PG, default=0, server_default="0")
    muted: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class ChatMessage(Base):
    """Een bericht: kind "text", "file" (node_id: een gedeeld bestand of map; meta: naam, mime,
    grootte op het moment van delen), "call" (meta: media, duur, gemist) of "system" (meta:
    event, wie). Verwijderd = deleted_at gezet en de inhoud leeg."""

    __tablename__ = "chat_message"
    __table_args__ = (Index("ix_chat_message_room_id", "room_id", "id"),)

    id: Mapped[int] = mapped_column(BIGINT_PG, primary_key=True, autoincrement=True)
    room_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("chat_room.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    kind: Mapped[str] = mapped_column(String(8))
    body: Mapped[str] = mapped_column(Text, default="", server_default="")
    node_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("node.id", ondelete="SET NULL"), nullable=True
    )
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    reply_to: Mapped[int | None] = mapped_column(BIGINT_PG, nullable=True)
    edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# --- Budget (plugin budget, migratie 0051, docs/budget.md) ----------------------------------
# Een budget zoals Actual Budget: een boek met rekeningen, categorieën in groepen, transacties en
# per maand per categorie het gebudgetteerde bedrag (enveloppen). Bedragen in centen (uitgaven
# negatief), datums als DATE. Weg met het boek (ON DELETE CASCADE), het boek weg met zijn
# eigenaar.


class BudgetBook(Base):
    """Een budget (zoals een budgetbestand van Actual). members: de ids van andere gebruikers
    die mee mogen werken (bewerken); settings: o.a. "hold" (bedrag per maand opzij voor de
    volgende maand) en de bron van een import."""

    __tablename__ = "budget_book"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200))
    currency: Mapped[str] = mapped_column(String(3), default="EUR", server_default="EUR")
    members: Mapped[list] = mapped_column(JSON, default=list)
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class BudgetAccount(Base):
    """Een rekening: on_budget telt mee voor de enveloppen (zichtrekening, cash, kredietkaart),
    anders alleen voor het vermogen (spaarrekening, beleggingen, lening)."""

    __tablename__ = "budget_account"
    __table_args__ = (Index("ix_budget_account_book", "book_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    book_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("budget_book.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(16), default="checking", server_default="checking")
    on_budget: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    closed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    sort: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    notes: Mapped[str] = mapped_column(Text, default="", server_default="")
    source: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class BudgetGroup(Base):
    """Een groep categorieën; is_income: de groep met inkomsten (wat erin valt, is te
    budgetteren)."""

    __tablename__ = "budget_group"
    __table_args__ = (Index("ix_budget_group_book", "book_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    book_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("budget_book.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200))
    is_income: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    hidden: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    sort: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    source: Mapped[str | None] = mapped_column(String(120), nullable=True)


class BudgetCategory(Base):
    """Een envelop. rollover: een tekort schuift mee naar de volgende maand (anders gaat het af
    van "Te budgetteren"). goal: een doel ({"type": "monthly", "amount"} of {"type": "target",
    "amount", "by": "JJJJ-MM"})."""

    __tablename__ = "budget_category"
    __table_args__ = (Index("ix_budget_category_book", "book_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    book_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("budget_book.id", ondelete="CASCADE"))
    group_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("budget_group.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200))
    hidden: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    rollover: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    goal: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="", server_default="")
    sort: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    source: Mapped[str | None] = mapped_column(String(120), nullable=True)


class BudgetPayee(Base):
    """Een begunstigde; category_id: de categorie die hij de laatste keer kreeg (zo vult een
    nieuwe transactie ze zelf in, zoals "learn categories" van Actual)."""

    __tablename__ = "budget_payee"
    __table_args__ = (Index("ix_budget_payee_book_name", "book_id", "name"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    book_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("budget_book.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(300))
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("budget_category.id", ondelete="SET NULL"), nullable=True
    )
    source: Mapped[str | None] = mapped_column(String(120), nullable=True)


class BudgetTx(Base):
    """Een transactie. Een gesplitste transactie is een ouder (is_parent, het totaal) met
    kinderen (parent_id) die elk een categorie hebben; de ouder zelf telt dan niet voor een
    categorie. Een overschrijving tussen twee eigen rekeningen is een paar (transfer_id wijst naar
    de andere helft). imported_id: de sleutel van een bankimport (FITID of een hash), zodat
    opnieuw importeren niets dubbel zet."""

    __tablename__ = "budget_tx"
    __table_args__ = (
        Index("ix_budget_tx_book_date", "book_id", "date"),
        Index("ix_budget_tx_account_date", "account_id", "date"),
        Index("ix_budget_tx_category", "category_id"),
        Index("ix_budget_tx_parent", "parent_id"),
        Index("ix_budget_tx_imported", "account_id", "imported_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    book_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("budget_book.id", ondelete="CASCADE"))
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("budget_account.id", ondelete="CASCADE")
    )
    date: Mapped[date] = mapped_column(Date)
    amount: Mapped[int] = mapped_column(BigInteger, default=0)
    payee_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("budget_payee.id", ondelete="SET NULL"), nullable=True
    )
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("budget_category.id", ondelete="SET NULL"), nullable=True
    )
    notes: Mapped[str] = mapped_column(Text, default="", server_default="")
    cleared: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    reconciled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    is_parent: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("budget_tx.id", ondelete="CASCADE"), nullable=True
    )
    transfer_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    schedule_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    imported_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class BudgetMonth(Base):
    """Wat er in een maand (JJJJMM) in een envelop gestoken is (in centen)."""

    __tablename__ = "budget_month"
    __table_args__ = (
        UniqueConstraint("category_id", "month", name="uq_budget_month_category"),
        Index("ix_budget_month_book", "book_id", "month"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    book_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("budget_book.id", ondelete="CASCADE"))
    category_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("budget_category.id", ondelete="CASCADE")
    )
    month: Mapped[int] = mapped_column(Integer)
    amount: Mapped[int] = mapped_column(BigInteger, default=0)


class BudgetRule(Base):
    """Een regel bij een nieuwe of geïmporteerde transactie: conditions [{field, op, value}]
    (field payee, notes of amount; op is, contains, starts, gt, lt), actions [{field, value}]
    (category, payee, notes)."""

    __tablename__ = "budget_rule"
    __table_args__ = (Index("ix_budget_rule_book", "book_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    book_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("budget_book.id", ondelete="CASCADE"))
    conditions: Mapped[list] = mapped_column(JSON, default=list)
    actions: Mapped[list] = mapped_column(JSON, default=list)
    sort: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class BudgetSchedule(Base):
    """Een vaste transactie (huur, abonnement, loon): elke `every` `unit` (week, month, year)
    vanaf next_date. auto: de taak boekt ze zelf op de dag; anders staat ze klaar om te
    bevestigen."""

    __tablename__ = "budget_schedule"
    __table_args__ = (Index("ix_budget_schedule_next", "active", "next_date"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    book_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("budget_book.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200))
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("budget_account.id", ondelete="CASCADE")
    )
    payee_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("budget_payee.id", ondelete="SET NULL"), nullable=True
    )
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("budget_category.id", ondelete="SET NULL"), nullable=True
    )
    amount: Mapped[int] = mapped_column(BigInteger, default=0)
    next_date: Mapped[date] = mapped_column(Date)
    every: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    unit: Mapped[str] = mapped_column(String(8), default="month", server_default="month")
    auto: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    notes: Mapped[str] = mapped_column(Text, default="", server_default="")
    source: Mapped[str | None] = mapped_column(String(120), nullable=True)


class ShopList(Base):
    """Een boodschappenlijst (plugin boodschappen, migratie 0052, docs/boodschappen.md). Van één
    eigenaar; leden (ShopMember) zien en wijzigen hem mee, zoals een gedeelde lijst in Bring! of
    OurGroceries."""

    __tablename__ = "shop_list"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ShopMember(Base):
    """Wie een boodschappenlijst mee mag gebruiken (naast de eigenaar)."""

    __tablename__ = "shop_member"

    list_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("shop_list.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), primary_key=True, index=True
    )


class ShopItem(Base):
    """Eén ding op een boodschappenlijst. category is een afdeling van de winkel
    (app/boodschappen.py, CATEGORIES); checked = in de kar."""

    __tablename__ = "shop_item"
    __table_args__ = (Index("ix_shop_item_list", "list_id", "checked"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    list_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("shop_list.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200))
    amount: Mapped[str] = mapped_column(String(60), default="", server_default="")
    note: Mapped[str] = mapped_column(String(300), default="", server_default="")
    category: Mapped[str] = mapped_column(String(24), default="overig", server_default="overig")
    checked: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    added_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )
    # Uit welk recept (plugin thuis-recepten), of leeg
    recipe: Mapped[str] = mapped_column(String(200), default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ShopKnown(Base):
    """Wat een lijst al eens had: voor suggesties (vaak gekocht) en om de afdeling te onthouden
    die iemand zelf koos. key = de naam in kleine letters zonder accenten."""

    __tablename__ = "shop_known"

    list_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("shop_list.id", ondelete="CASCADE"), primary_key=True
    )
    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(24), default="overig", server_default="overig")
    times: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SyncDevice(Base):
    """Een apparaat waarmee iemand synchroniseert (plugin sync, migratie 0053,
    docs/synchroniseren.md): een Syncthing-apparaat (telefoon, pc, NAS) met zijn apparaat-ID.
    Het platform is zelf één apparaat (app/sync/ident.py); elke gebruiker kent zijn eigen
    apparaten. addresses: "dynamic" (het apparaat belt zelf aan, of lokale ontdekking) en/of
    tcp://host:poort. auto_accept: mappen die dit apparaat aanbiedt meteen aannemen."""

    __tablename__ = "sync_device"
    __table_args__ = (UniqueConstraint("user_id", "device_id", name="uq_sync_device_user"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), index=True
    )
    device_id: Mapped[str] = mapped_column(String(63), index=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    addresses: Mapped[list] = mapped_column(JSON, default=list)
    paused: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    auto_accept: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_seen: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_address: Mapped[str | None] = mapped_column(String(300), nullable=True)


class SyncFolder(Base):
    """Een gedeelde map (plugin sync): een map in Bestanden (node_id) die met apparaten
    synchroniseert onder een map-ID dat op elk apparaat gelijk is (folder_id, uniek op het hele
    platform: het platform is één apparaat). type: sendreceive, sendonly of receiveonly.
    devices: de apparaat-ID's waarmee hij gedeeld is. index_id: het nummer van onze index
    (nieuw = de andere kant vraagt alles opnieuw). requested: een vraag van de web-app aan de
    motor ("scan", "override", "revert"), die hem daarna leegmaakt."""

    __tablename__ = "sync_folder"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), index=True
    )
    folder_id: Mapped[str] = mapped_column(String(64), unique=True)
    label: Mapped[str] = mapped_column(String(200), default="")
    node_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("node.id", ondelete="SET NULL"), nullable=True
    )
    type: Mapped[str] = mapped_column(String(12), default="sendreceive")
    devices: Mapped[list] = mapped_column(JSON, default=list)
    paused: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    rescan_s: Mapped[int] = mapped_column(Integer, default=60, server_default="60")
    ignore_delete: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    ignore: Mapped[str] = mapped_column(Text, default="", server_default="")
    max_conflicts: Mapped[int] = mapped_column(Integer, default=10, server_default="10")
    order: Mapped[str] = mapped_column(String(16), default="random", server_default="random")
    index_id: Mapped[int] = mapped_column(BigInteger, default=0)
    requested: Mapped[str | None] = mapped_column(String(16), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SyncFile(Base):
    """Eén regel uit de index van een gedeelde map (plugin sync): wat een apparaat van een pad
    weet, zoals FileInfo van Syncthing. device "" = het platform zelf. key = de eerste 32
    hextekens van sha256(name) (een lang pad past niet in een index). blocks = de SHA-256 van
    elk blok achter elkaar (32 bytes per blok; elk blok is block_size groot, behalve het
    laatste). version = de versievector (protobuf). Alleen voor het platform: node_id en blob
    (de inhoud, om een wijziging zonder lezen te zien) en local_changed (een wijziging in een
    map die alleen ontvangt: niet verstuurd)."""

    __tablename__ = "sync_file"
    __table_args__ = (
        Index("ix_sync_file_seq", "folder_id", "device", "sequence"),
        Index("ix_sync_file_blocks_hash", "blocks_hash"),
        Index("ix_sync_file_blob", "blob"),
    )

    folder_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sync_folder.id", ondelete="CASCADE"), primary_key=True
    )
    device: Mapped[str] = mapped_column(String(63), primary_key=True)
    key: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    type: Mapped[int] = mapped_column(Integer, default=0)
    size: Mapped[int] = mapped_column(BigInteger, default=0)
    permissions: Mapped[int] = mapped_column(Integer, default=0)
    modified_s: Mapped[int] = mapped_column(BigInteger, default=0)
    modified_ns: Mapped[int] = mapped_column(Integer, default=0)
    modified_by: Mapped[int] = mapped_column(BigInteger, default=0)
    deleted: Mapped[bool] = mapped_column(Boolean, default=False)
    invalid: Mapped[bool] = mapped_column(Boolean, default=False)
    no_permissions: Mapped[bool] = mapped_column(Boolean, default=False)
    version: Mapped[bytes] = mapped_column(LargeBinary, default=b"")
    sequence: Mapped[int] = mapped_column(BigInteger, default=0)
    block_size: Mapped[int] = mapped_column(Integer, default=0)
    blocks: Mapped[bytes] = mapped_column(LargeBinary, default=b"")
    blocks_hash: Mapped[bytes] = mapped_column(LargeBinary, default=b"")
    symlink_target: Mapped[bytes] = mapped_column(LargeBinary, default=b"")
    node_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    blob: Mapped[str | None] = mapped_column(String(64), nullable=True)
    local_changed: Mapped[bool] = mapped_column(Boolean, default=False)


class SyncRemote(Base):
    """Het indexnummer dat een ander apparaat voor een gedeelde map gebruikt (plugin sync):
    zo weten we na een nieuwe verbinding of we zijn index kunnen aanvullen of opnieuw moeten
    beginnen (ClusterConfig van Syncthing)."""

    __tablename__ = "sync_remote"

    folder_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sync_folder.id", ondelete="CASCADE"), primary_key=True
    )
    device: Mapped[str] = mapped_column(String(63), primary_key=True)
    index_id: Mapped[int] = mapped_column(BigInteger, default=0)


# --- Webscraper (plugin webscraper, migratie 0054, docs/webscraper.md) --------------------------


class ScrapeJob(Base):
    """Een opdracht van de webscraper: welke adressen, welke items (een selector of JSON-pad) en
    welke velden per item (`fields`: [{name, selector, attr, regex, all, key}]). Om de
    `interval_min` minuten (None = alleen met de hand). headers: versleuteld (Cookie,
    Authorization). running_at: het slot terwijl een run loopt (één tegelijk, ook in het
    cluster). feed_key: de sleutel van de RSS/JSON-feed (None = geen feed)."""

    __tablename__ = "scrape_job"
    __table_args__ = (
        Index("ix_scrape_job_user", "user_id"),
        Index("ix_scrape_job_next", "next_run_at"),
        UniqueConstraint("feed_key", name="uq_scrape_job_feed_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200))
    urls: Mapped[list] = mapped_column(JSON, default=list)
    source: Mapped[str] = mapped_column(String(10), default="html")
    method: Mapped[str] = mapped_column(String(10), default="GET")
    body: Mapped[str] = mapped_column(Text, default="")
    headers: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    item: Mapped[str] = mapped_column(String(1000), default="")
    fields: Mapped[list] = mapped_column(JSON, default=list)
    next: Mapped[str] = mapped_column(String(1000), default="")
    max_pages: Mapped[int] = mapped_column(Integer, default=1)
    detail_field: Mapped[str] = mapped_column(String(60), default="")
    detail_fields: Mapped[list] = mapped_column(JSON, default=list)
    delay_ms: Mapped[int] = mapped_column(Integer, default=1000)
    interval_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notify: Mapped[str] = mapped_column(String(10), default="new")
    webhook: Mapped[str] = mapped_column(String(2000), default="")
    keep: Mapped[int] = mapped_column(Integer, default=1000)
    paused: Mapped[bool] = mapped_column(Boolean, default=False)
    feed_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    running_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_ok_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    last_new: Mapped[int] = mapped_column(Integer, default=0)
    seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ScrapeItem(Base):
    """Eén gevonden item: `data` = de velden van de lijstpagina, `detail` = die van de
    detailpagina (als de opdracht die volgt), `prev` = de vorige data bij een wijziging. key: de
    sha256 van de sleutelvelden (of van alle velden)."""

    __tablename__ = "scrape_item"
    __table_args__ = (
        UniqueConstraint("job_id", "key", name="uq_scrape_item_key"),
        Index("ix_scrape_item_job_first", "job_id", "first_seen"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("scrape_job.id", ondelete="CASCADE"))
    key: Mapped[str] = mapped_column(String(64))
    # De plaats op de pagina('s) bij de laatste run die het zag: zo blijft de volgorde van de site
    pos: Mapped[int] = mapped_column(Integer, default=0)
    url: Mapped[str] = mapped_column(String(2000), default="")
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    prev: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    detail: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    detail_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ScrapeRun(Base):
    """Eén run van een opdracht: status running, ok, partial (een deel van de pagina's lukte
    niet) of failed, met de tellers. Per opdracht de laatste 50."""

    __tablename__ = "scrape_run"
    __table_args__ = (Index("ix_scrape_run_job_started", "job_id", "started_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("scrape_job.id", ondelete="CASCADE"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="running")
    manual: Mapped[bool] = mapped_column(Boolean, default=False)
    pages: Mapped[int] = mapped_column(Integer, default=0)
    found: Mapped[int] = mapped_column(Integer, default=0)
    new: Mapped[int] = mapped_column(Integer, default=0)
    changed: Mapped[int] = mapped_column(Integer, default=0)
    gone: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(String(300), nullable=True)


class OpnsenseBackup(Base):
    """Eén versie van de config van OPNsense (plugin opnsense, docs/opnsense.md): gepland
    (source "auto"), met de hand ("manual") of ingelezen uit een bestand ("import"). `content`
    is de config.xml, gecomprimeerd en versleuteld (AES-GCM, sleutel uit het app-geheim; zie
    app/opnsense/config.py): er staan wachtwoord-hashes en sleutels van OPNsense in. `sha256` is
    van de leesbare XML (dezelfde config twee keer = één versie). `revision_time` zoals in de
    config (<revision><time>): daarmee vindt het terugzetten via de API dezelfde versie in de
    geschiedenis van OPNsense terug. Vastgezet (`pinned`) = nooit vanzelf opgeruimd."""

    __tablename__ = "opnsense_backup"
    __table_args__ = (
        Index("ix_opnsense_backup_created", "created_at"),
        UniqueConstraint("sha256", name="uq_opnsense_backup_sha256"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )
    source: Mapped[str] = mapped_column(String(10), default="auto")
    hostname: Mapped[str] = mapped_column(String(255), default="")
    revision_time: Mapped[str] = mapped_column(String(40), default="")
    revision_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revision_user: Mapped[str] = mapped_column(String(200), default="")
    revision_desc: Mapped[str] = mapped_column(String(500), default="")
    size: Mapped[int] = mapped_column(Integer, default=0)
    sha256: Mapped[str] = mapped_column(String(64))
    note: Mapped[str] = mapped_column(String(300), default="")
    pinned: Mapped[bool] = mapped_column(Boolean, default=False)
    content: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)


# --- Boeken (plugin boeken, migratie 0056, docs/boeken.md) -------------------------------------


class BookAuthor(Base):
    """Een schrijver in een bibliotheek Boeken (een author in Readarr). path: de map van de
    schrijver in de bibliotheek (een naam, geen pad; None zolang er niets op schijf staat).
    monitored: zijn boeken volgen; monitor_new: wat er met een nieuw boek bij het vernieuwen
    gebeurt (all = volgen, none = niet). want: welk formaat de app zoekt (ebook, audiobook of
    both). ol_key: de sleutel bij Open Library (OL…A); ids: andere sleutels (readarr, …).
    photo: de sha van de foto in de eigen opslag (app/boeken/covers.py)."""

    __tablename__ = "book_author"
    __table_args__ = (
        Index("ix_book_author_library", "library_id"),
        UniqueConstraint("library_id", "ol_key", name="uq_book_author_ol"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    library_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("media_library.id", ondelete="CASCADE")
    )
    name: Mapped[str] = mapped_column(String(300))
    sort_name: Mapped[str] = mapped_column(String(300), default="")
    ol_key: Mapped[str | None] = mapped_column(String(20), nullable=True)
    bio: Mapped[str | None] = mapped_column(Text, nullable=True)
    photo_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    photo: Mapped[str | None] = mapped_column(String(64), nullable=True)
    path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    monitored: Mapped[bool] = mapped_column(Boolean, default=True)
    monitor_new: Mapped[str] = mapped_column(String(8), default="all")
    want: Mapped[str] = mapped_column(String(10), default="ebook")
    source: Mapped[str] = mapped_column(String(12), default="openlibrary")
    ids: Mapped[dict] = mapped_column(JSON, default=dict)
    added_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    refreshed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Book(Base):
    """Een boek van een schrijver (een book in Readarr). path: waar het op schijf staat, relatief
    aan de map van de bibliotheek ("Schrijver/Titel (1989)" of een los bestand); None zolang er
    niets staat. Wat er staat (e-book, luisterboek, bestanden) leest app/boeken/library.py uit de
    boom; hier alleen wat de boom niet weet. alt_titles: andere titels (bv. de Nederlandse) om op
    te zoeken en te herkennen. cover_id: de hoes bij Open Library, cover_url: een hoes van elders
    (bv. Readarr), cover: de sha in de eigen opslag."""

    __tablename__ = "book"
    __table_args__ = (
        Index("ix_book_library", "library_id"),
        Index("ix_book_author", "author_id"),
        UniqueConstraint("library_id", "ol_key", name="uq_book_ol"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    library_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("media_library.id", ondelete="CASCADE")
    )
    author_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("book_author.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(500))
    alt_titles: Mapped[list] = mapped_column(JSON, default=list)
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    release_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    ol_key: Mapped[str | None] = mapped_column(String(20), nullable=True)
    isbn: Mapped[str | None] = mapped_column(String(20), nullable=True)
    series: Mapped[str | None] = mapped_column(String(300), nullable=True)
    series_pos: Mapped[str | None] = mapped_column(String(20), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    language: Mapped[str | None] = mapped_column(String(8), nullable=True)
    pages: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cover_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cover_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    cover: Mapped[str | None] = mapped_column(String(64), nullable=True)
    monitored: Mapped[bool] = mapped_column(Boolean, default=True)
    want: Mapped[str] = mapped_column(String(10), default="ebook")
    path: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    source: Mapped[str] = mapped_column(String(12), default="openlibrary")
    ids: Mapped[dict] = mapped_column(JSON, default=dict)
    added_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    searched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Wanneer de app de gegevens bij Open Library aanvulde (of het probeerde)
    enriched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BookGrab(Base):
    """Een release die de app (of een beheerder) voor een boek koos, in één formaat: zoals
    ArrGrab. state: downloading | importing | imported | failed. Een mislukte release staat op
    de zwarte lijst van dat boek (guid) tot iemand hem uit de geschiedenis haalt."""

    __tablename__ = "book_grab"
    __table_args__ = (
        Index("ix_book_grab_book", "book_id"),
        Index("ix_book_grab_state", "state"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    book_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("book.id", ondelete="CASCADE"))
    format: Mapped[str] = mapped_column(String(10))
    release: Mapped[str] = mapped_column(String(500))
    indexer: Mapped[str] = mapped_column(String(200), default="")
    guid: Mapped[str] = mapped_column(String(1000), default="")
    size: Mapped[int] = mapped_column(BigInteger, default=0)
    quality: Mapped[str] = mapped_column(String(20), default="")
    state: Mapped[str] = mapped_column(String(12), default="downloading")
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    staged: Mapped[str | None] = mapped_column(String(500), nullable=True)
    started_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BookRead(Base):
    """Mijn boeken (plugin boeken, migratie 0065): wat één gebruiker met een boek doet. status:
    want (wil ik lezen), reading (aan het lezen), read (gelezen) of stopped (gestopt). stars 1-5.
    percent: hoe ver (0-100), uit de lezer of met de hand. place: zijn plek in het e-book
    ({"node": id, "chapter": n, "fraction": 0-1}) zodat de lezer daar verder gaat."""

    __tablename__ = "book_read"
    __table_args__ = (
        Index("ix_book_read_user_status", "user_id", "status"),
        Index("ix_book_read_book_id", "book_id"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
    )
    book_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("book.id", ondelete="CASCADE"), primary_key=True
    )
    status: Mapped[str] = mapped_column(String(8), default="want")
    stars: Mapped[int | None] = mapped_column(Integer, nullable=True)
    started_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    finished_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    percent: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    place: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class FindDevice(Base):
    """Een toestel van een gebruiker voor Toestel zoeken (plugin toestel-zoeken,
    docs/toestel-zoeken.md). De Android-app meldt zich aan met de login van de gebruiker en
    krijgt een eigen sleutel (`token_hash` = sha256 ervan; null = uitgezet op het toestel);
    daarmee meldt het toestel zijn plek en haalt het opdrachten op, ook als de login van de
    app verlopen is. `install_id` is de vaste id van de installatie (één rij per gebruiker)."""

    __tablename__ = "find_device"
    __table_args__ = (
        UniqueConstraint("user_id", "install_id", name="uq_find_device_install"),
        UniqueConstraint("token_hash", name="uq_find_device_token"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), index=True
    )
    install_id: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(80))
    model: Mapped[str] = mapped_column(String(120), default="")
    os: Mapped[str] = mapped_column(String(40), default="")
    app_version: Mapped[str] = mapped_column(String(20), default="")
    token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    battery: Mapped[int | None] = mapped_column(Integer, nullable=True)
    charging: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    network: Mapped[str] = mapped_column(String(20), default="")
    interval_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    direct: Mapped[bool] = mapped_column(Boolean, default=False)
    # Waarom het toestel niets meer meldt, zoals het toestel het zegt (bv. geen toestemming
    # voor de locatie); leeg = niets aan de hand
    problem: Mapped[str] = mapped_column(String(40), default="")


class FindLocation(Base):
    """Een plek die een toestel meldde. `at` is het moment van de meting op het toestel,
    `received_at` wanneer het platform ze kreeg. `reason`: schedule (de vaste ronde), locate
    (de opdracht "Nu zoeken") of app (met de hand in de app)."""

    __tablename__ = "find_location"
    __table_args__ = (Index("ix_find_location_device_at", "device_id", "at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    device_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("find_device.id", ondelete="CASCADE"))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    accuracy: Mapped[float | None] = mapped_column(Float, nullable=True)
    altitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    speed: Mapped[float | None] = mapped_column(Float, nullable=True)
    bearing: Mapped[float | None] = mapped_column(Float, nullable=True)
    provider: Mapped[str] = mapped_column(String(20), default="")
    battery: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reason: Mapped[str] = mapped_column(String(10), default="schedule")


class FindCommand(Base):
    """Een opdracht aan een toestel: ring (laten rinkelen, met een bericht erbij), stop of
    locate (nu de plek melden). status: pending → delivered (het toestel kreeg ze) → busy (het
    toestel rinkelt) → done of failed; expired als het toestel ze niet op tijd ophaalde."""

    __tablename__ = "find_command"
    __table_args__ = (Index("ix_find_command_device_status", "device_id", "status"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    device_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("find_device.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(12))
    message: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(12), default="pending")
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    detail: Mapped[str] = mapped_column(String(300), default="")


# --- Workouts (plugin workouts, migratie 0058, docs/workouts.md): vervangt wger ---------------


class WorkoutExercise(Base):
    """Een oefening. owner_id NULL = een standaardoefening (app/workouts/standard.py, voor
    iedereen, vaste id's); anders een eigen oefening van die gebruiker. kind zegt wat je per set
    noteert: weight (gewicht + herhalingen), reps (alleen herhalingen), time (seconden) of
    distance (meters). wger_id: de oefening in wger waaruit ze overgenomen is."""

    __tablename__ = "workout_exercise"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(120))
    name_en: Mapped[str] = mapped_column(String(120), default="")
    category: Mapped[str] = mapped_column(String(20))
    equipment: Mapped[str] = mapped_column(String(20), default="")
    kind: Mapped[str] = mapped_column(String(10), default="weight")
    notes: Mapped[str] = mapped_column(Text, default="")
    wger_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    # Migratie 0063: de spieren (app/workouts/standard.py, MUSCLES), primair en secundair, en
    # andere namen waarop je de oefening vindt
    muscles: Mapped[list[str]] = mapped_column(JSON, default=list)
    muscles2: Mapped[list[str]] = mapped_column(JSON, default=list)
    aliases: Mapped[str] = mapped_column(String(300), default="")


class WorkoutRoutine(Base):
    """Een schema (in wger een routine): oefeningen per dag met de geplande sets."""

    __tablename__ = "workout_routine"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(Text, default="")
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    wger_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    # Migratie 0063: van wanneer tot wanneer, en op welke weekdagen (0 = maandag) elke dag van
    # het schema valt: {"Push": [0, 3]}; voor de kalender en iCal
    start: Mapped[date | None] = mapped_column(Date, nullable=True)
    end: Mapped[date | None] = mapped_column(Date, nullable=True)
    schedule: Mapped[dict[str, list[int]]] = mapped_column(JSON, default=dict)


class WorkoutRoutineItem(Base):
    """Eén oefening op een dag van een schema. reps is tekst ("8-12", "5", "AMRAP")."""

    __tablename__ = "workout_routine_item"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    routine_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workout_routine.id", ondelete="CASCADE"), index=True
    )
    day: Mapped[str] = mapped_column(String(60), default="")
    position: Mapped[int] = mapped_column(Integer, default=0)
    exercise_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workout_exercise.id", ondelete="CASCADE")
    )
    sets: Mapped[int] = mapped_column(Integer, default=3)
    reps: Mapped[str] = mapped_column(String(20), default="")
    weight: Mapped[float | None] = mapped_column(Float, nullable=True)
    rest_s: Mapped[int | None] = mapped_column(Integer, nullable=True)
    note: Mapped[str] = mapped_column(String(300), default="")
    # Migratie 0063: superset (dezelfde letter op dezelfde dag = na elkaar zonder rust), het
    # doel voor herhalingen over (RIR) en de progressie (app/workouts/progress.py)
    superset: Mapped[str] = mapped_column(String(4), default="")
    rir: Mapped[float | None] = mapped_column(Float, nullable=True)
    progression: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class WorkoutSession(Base):
    """Een training (in wger een workout session): wanneer, welk schema en welke dag, notities en
    een indruk (1 slecht, 2 gewoon, 3 goed). wger_id: "s:<sessie>" of "d:<datum>" uit wger, zodat
    opnieuw overnemen niets dubbel maakt."""

    __tablename__ = "workout_session"
    __table_args__ = (Index("ix_workout_session_owner_start", "owner_id", "started_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    routine_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workout_routine.id", ondelete="SET NULL"), nullable=True
    )
    day: Mapped[str] = mapped_column(String(60), default="")
    name: Mapped[str] = mapped_column(String(100), default="")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    impression: Mapped[int | None] = mapped_column(Integer, nullable=True)
    wger_id: Mapped[str | None] = mapped_column(String(60), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class WorkoutSet(Base):
    """Eén set in een training. Gewicht in kg, afstand in meter. done = gedaan (een set uit het
    schema die je nog niet deed, staat er met done False)."""

    __tablename__ = "workout_set"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workout_session.id", ondelete="CASCADE"), index=True
    )
    exercise_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workout_exercise.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int] = mapped_column(Integer, default=0)
    reps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    weight: Mapped[float | None] = mapped_column(Float, nullable=True)
    seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    distance: Mapped[float | None] = mapped_column(Float, nullable=True)
    rir: Mapped[float | None] = mapped_column(Float, nullable=True)
    done: Mapped[bool] = mapped_column(Boolean, default=True)
    note: Mapped[str] = mapped_column(String(200), default="")
    # Migratie 0063: de rust na deze set (seconden, van de rusttimer)
    rest_s: Mapped[int | None] = mapped_column(Integer, nullable=True)


class BodyWeight(Base):
    """Het lichaamsgewicht van een gebruiker op een dag (kg); één per dag."""

    __tablename__ = "body_weight"
    __table_args__ = (UniqueConstraint("owner_id", "day", name="uq_body_weight_day"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    day: Mapped[date] = mapped_column(Date)
    weight: Mapped[float] = mapped_column(Float)
    note: Mapped[str] = mapped_column(String(200), default="")


class MeldingProbleem(Base):
    """Een probleem in het Meldingscentrum (plugin meldingen, migratie 0059, docs/meldingen.md):
    alle ntfy-berichten van één kanaal (topic per applicatie op de centrale ntfy) met dezelfde
    probleem-ID (de sequence_id van ntfy) samen. Een "Opgelost"-bericht met dezelfde ID sluit hem,
    een herhaling telt op (count). Een bericht van prioriteit 1-2 is info: meteen dicht."""

    __tablename__ = "melding_probleem"
    __table_args__ = (
        UniqueConstraint("kanaal", "sleutel", name="uq_melding_probleem_sleutel"),
        Index("ix_melding_probleem_last_at", "last_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    kanaal: Mapped[str] = mapped_column(String(64))
    sleutel: Mapped[str] = mapped_column(String(200))
    title: Mapped[str] = mapped_column(String(500), default="")
    message: Mapped[str] = mapped_column(Text, default="")
    priority: Mapped[int] = mapped_column(Integer, default=3)
    tags: Mapped[list] = mapped_column(JSON, default=list)
    click: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    first_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    count: Mapped[int] = mapped_column(Integer, default=1)
    open: Mapped[bool] = mapped_column(Boolean, default=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class MeldingBericht(Base):
    """Eén ntfy-bericht van een probleem (de geschiedenis). ntfy_id is uniek per kanaal: zo komt
    hetzelfde bericht nooit twee keer binnen, ook niet als elke node van het cluster ophaalt."""

    __tablename__ = "melding_bericht"
    __table_args__ = (UniqueConstraint("kanaal", "ntfy_id", name="uq_melding_bericht_ntfy_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    probleem_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("melding_probleem.id", ondelete="CASCADE"), index=True
    )
    kanaal: Mapped[str] = mapped_column(String(64))
    ntfy_id: Mapped[str] = mapped_column(String(64))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    title: Mapped[str] = mapped_column(String(500), default="")
    message: Mapped[str] = mapped_column(Text, default="")
    priority: Mapped[int] = mapped_column(Integer, default=3)
    opgelost: Mapped[bool] = mapped_column(Boolean, default=False)


class MeldingGelezen(Base):
    """Gelezen per gebruiker en probleem. read_at None = bewust ongelezen gezet (gaat voor op
    "alles gelezen"); een probleem dat na read_at opnieuw kwam, is weer ongelezen."""

    __tablename__ = "melding_gelezen"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
    )
    probleem_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("melding_probleem.id", ondelete="CASCADE"), primary_key=True
    )
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class MeldingLezer(Base):
    """Per gebruiker: alles wat vóór alles_gelezen_at binnenkwam, is gelezen ("alles als
    gelezen" zonder een rij per probleem)."""

    __tablename__ = "melding_lezer"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
    )
    alles_gelezen_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class DlPackage(Base):
    """Een pakket van de downloader (plugin downloader, migratie 0062; vervangt pyLoad): een of
    meer links die samen naar één plek gaan. target "cloud": in de map folder_id in Bestanden;
    "pc": de server houdt het bestand even bij, en de gebruiker haalt het met de browser op.
    scan: elk bestand eerst door ClamAV (plugin virusscan); extract: archieven uitpakken."""

    __tablename__ = "dl_package"
    __table_args__ = (Index("ix_dl_package_user", "user_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200))
    target: Mapped[str] = mapped_column(String(10), default="cloud")
    folder_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    scan: Mapped[bool] = mapped_column(Boolean, default=False)
    extract: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class DlItem(Base):
    """Eén link van een pakket (plugin downloader, migratie 0062). kind: http, ftp, video (via de
    YouTube-helper, yt-dlp) of torrent (via Media → Torrents: torrent_id). state: queued, active,
    paused, done, failed, infected (ClamAV vond iets; het bestand is weg). De delen staan tot het
    einde in de werkmap van de plugin, zodat hervatten (ook na een herstart) verder gaat waar het
    was. Klaar: node_id (in Bestanden) of path (voor de pc, onder de map van de plugin)."""

    __tablename__ = "dl_item"
    __table_args__ = (
        Index("ix_dl_item_package", "package_id"),
        Index("ix_dl_item_state", "state"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    package_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("dl_package.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer, default=0)
    url: Mapped[str] = mapped_column(String(4000))
    kind: Mapped[str] = mapped_column(String(10), default="http")
    # Bij video: "video" of "audio" (alleen het geluid, mp3)
    mode: Mapped[str] = mapped_column(String(10), default="video")
    name: Mapped[str] = mapped_column(String(255), default="")
    size: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    done_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    speed: Mapped[int] = mapped_column(Integer, default=0)
    parts: Mapped[int] = mapped_column(Integer, default=1)
    state: Mapped[str] = mapped_column(String(12), default="queued")
    error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    virus: Mapped[str | None] = mapped_column(String(200), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_try_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    node_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    torrent_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WorkoutMeasureCat(Base):
    """Een soort lichaamsmaat van een gebruiker (vetpercentage %, taille cm, ...), zoals de
    categorieën van metingen in wger (migratie 0063)."""

    __tablename__ = "workout_measure_cat"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(60))
    unit: Mapped[str] = mapped_column(String(12), default="")
    position: Mapped[int] = mapped_column(Integer, default=0)
    wger_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class WorkoutMeasure(Base):
    """Eén meting van een lichaamsmaat op een dag."""

    __tablename__ = "workout_measure"
    __table_args__ = (UniqueConstraint("cat_id", "day", name="uq_workout_measure_day"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    cat_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workout_measure_cat.id", ondelete="CASCADE")
    )
    day: Mapped[date] = mapped_column(Date)
    value: Mapped[float] = mapped_column(Float)
    note: Mapped[str] = mapped_column(String(200), default="")


class WorkoutPhoto(Base):
    """Een voortgangsfoto: het bestand staat in Bestanden (Sport/Voortgangsfoto's), dit koppelt
    het aan een dag (de galerij van wger)."""

    __tablename__ = "workout_photo"
    __table_args__ = (Index("ix_workout_photo_owner_day", "owner_id", "day"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    node_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("node.id", ondelete="CASCADE"))
    day: Mapped[date] = mapped_column(Date)
    note: Mapped[str] = mapped_column(String(300), default="")
    wger_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


# --- Voeding (plugin voeding, Jonas 13-12: het voedingsdeel van wger; docs/voeding.md) ---------


class FoodItem(Base):
    """Een voedingsmiddel met waarden per 100 g (of ml): eigen, van Open Food Facts of uit wger."""

    __tablename__ = "food_item"
    __table_args__ = (Index("ix_food_item_owner_barcode", "owner_id", "barcode"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200))
    brand: Mapped[str] = mapped_column(String(120), default="")
    barcode: Mapped[str] = mapped_column(String(32), default="")
    kcal: Mapped[float] = mapped_column(Float, default=0.0)
    protein: Mapped[float] = mapped_column(Float, default=0.0)
    carbs: Mapped[float] = mapped_column(Float, default=0.0)
    sugar: Mapped[float | None] = mapped_column(Float, nullable=True)
    fat: Mapped[float] = mapped_column(Float, default=0.0)
    sat_fat: Mapped[float | None] = mapped_column(Float, nullable=True)
    fiber: Mapped[float | None] = mapped_column(Float, nullable=True)
    salt: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Een portie (bv. "1 snee" = 35 g); leeg = alleen gram
    unit_name: Mapped[str] = mapped_column(String(40), default="")
    unit_g: Mapped[float | None] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(8), default="eigen")
    source_id: Mapped[str] = mapped_column(String(64), default="")
    favorite: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )


class FoodPlan(Base):
    """Een voedingsplan: doelen per dag en vaste maaltijden (only_log: alleen bijhouden)."""

    __tablename__ = "food_plan"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(120))
    goal_kcal: Mapped[float | None] = mapped_column(Float, nullable=True)
    goal_protein: Mapped[float | None] = mapped_column(Float, nullable=True)
    goal_carbs: Mapped[float | None] = mapped_column(Float, nullable=True)
    goal_fat: Mapped[float | None] = mapped_column(Float, nullable=True)
    goal_fiber: Mapped[float | None] = mapped_column(Float, nullable=True)
    only_log: Mapped[bool] = mapped_column(Boolean, default=False)
    start: Mapped[date | None] = mapped_column(Date, nullable=True)
    end: Mapped[date | None] = mapped_column(Date, nullable=True)
    wger_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class FoodMeal(Base):
    __tablename__ = "food_meal"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    plan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("food_plan.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(60), default="")
    time: Mapped[str] = mapped_column(String(5), default="")
    position: Mapped[int] = mapped_column(Integer, default=0)


class FoodMealItem(Base):
    __tablename__ = "food_meal_item"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    meal_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("food_meal.id", ondelete="CASCADE"), index=True
    )
    item_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("food_item.id", ondelete="CASCADE"))
    grams: Mapped[float] = mapped_column(Float, default=100.0)
    position: Mapped[int] = mapped_column(Integer, default=0)


class FoodLog(Base):
    """Wat je at: een regel in het dagboek."""

    __tablename__ = "food_log"
    __table_args__ = (Index("ix_food_log_owner_day", "owner_id", "day"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    day: Mapped[date] = mapped_column(Date)
    time: Mapped[str] = mapped_column(String(5), default="")
    meal: Mapped[str] = mapped_column(String(60), default="")
    item_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("food_item.id", ondelete="CASCADE"))
    grams: Mapped[float] = mapped_column(Float, default=100.0)
    note: Mapped[str] = mapped_column(String(200), default="")
    wger_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
