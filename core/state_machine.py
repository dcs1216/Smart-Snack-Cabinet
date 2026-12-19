import sqlite3
from collections import Counter
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from math import isfinite
from pathlib import Path
from time import monotonic
from uuid import uuid4

from .database import DEFAULT_DATABASE_PATH, connect_database
from .inventory import find_available_candidates
from .transaction import record_purchase
from .returns import settle_loss, recognize_return


TAKE_SECONDS = 15
SELF_REPORT_SECONDS = 10


@dataclass(frozen=True)
class CabinetUpdate:
    kind: str
    user_id: int | None = None
    user_name: str | None = None
    weight_diff_g: float | None = None
    event_id: int | None = None
    product_names: tuple[str, ...] = ()
    amount: int | None = None


@dataclass
class _Taking:
    user: sqlite3.Row
    request_id: str
    deadline: float
    start_weight_g: float
    last_weight_g: float | None = None


@dataclass
class _Alert:
    event_id: int
    deadline: float
    weight_diff_g: float
    start_weight_g: float
    last_weight_g: float | None
    invalidated: bool = False


class CabinetStateMachine:
    def __init__(
        self,
        *,
        database_path: str | Path = DEFAULT_DATABASE_PATH,
        weight_change_threshold_g: float = 0.0,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        if (
            not isfinite(weight_change_threshold_g)
            or weight_change_threshold_g < 0
        ):
            raise ValueError(
                "Weight change threshold must be finite and nonnegative"
            )
        self._database_path = database_path
        self._threshold_g = weight_change_threshold_g
        self._clock = clock
        self._current_weight_g: float | None = None
        self._baseline_weight_g: float | None = None
        self._session: _Taking | _Alert | None = None
        self._registering = False

    @property
    def state(self) -> str:
        if isinstance(self._session, _Taking):
            return "taking"
        if isinstance(self._session, _Alert):
            return "alert"
        return "idle"

    def scan_card(self, rfid_uid: str) -> list[CabinetUpdate]:
        now = self._clock()
        self._sync_registration()
        updates = self._expire(now)
        if self._registering or any(u.kind == "unclaimed" for u in updates):
            return updates
        if isinstance(self._session, _Alert):
            session = self._session
            user = self._find_user(rfid_uid=rfid_uid)

            if user is None:
                updates.append(
                    CabinetUpdate(
                        "unknown_card",
                        event_id=session.event_id
                    )
                )
                return updates

            if session.last_weight_g is None or session.invalidated:
                return updates
            delta = session.start_weight_g - session.last_weight_g
            if delta <= self._threshold_g:
                return updates
            self._refresh_event_weight(session.event_id, delta)
            update = self._settle_purchase(
                user,
                delta,
                f"self-report:{session.event_id}",
                session.event_id,
            )

            self._baseline_weight_g = session.last_weight_g
            self._session = None
            updates.append(update)
            return updates

        if self._registering or self._session is not None:
            return updates

        user = self._find_user(rfid_uid=rfid_uid)
        if user is None:
            updates.append(CabinetUpdate("unknown_card"))
        elif self._current_weight_g is None:
            updates.append(
                CabinetUpdate("weight_unavailable", user["id"], user["name"])
            )
        else:
            self._session = _Taking(
                user=user,
                request_id=uuid4().hex,
                deadline=now + TAKE_SECONDS,
                start_weight_g=self._current_weight_g,
            )
            updates.append(CabinetUpdate("taking", user["id"], user["name"]))
        return updates

    def observe_weight(
        self, weight_g: float | None, *, stable: bool
    ) -> list[CabinetUpdate]:
        now = self._clock()
        measured_weight = (
            weight_g
            if stable and weight_g is not None and isfinite(weight_g)
            else None
        )
        with closing(connect_database(self._database_path)) as connection:
            with connection:
                connection.execute(
                    """
                    UPDATE scale_state
                    SET weight_g = coalesce(?, weight_g), stable = ?,
                        updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                    WHERE id = 1
                    """,
                    (measured_weight, int(measured_weight is not None)),
                )
            self._sync_registration(connection)

        if (isinstance(self._session, (_Taking, _Alert)) and not self._registering
                and now < self._session.deadline):
            self._session.last_weight_g = measured_weight
        if (isinstance(self._session, _Alert) and measured_weight is not None
                and not self._registering and now < self._session.deadline):
            session = self._session
            if not session.invalidated and abs(session.start_weight_g - measured_weight) <= min(2.0, self._threshold_g):
                self._update_event(session.event_id, "resolved", None, "restored_before_timeout")
                self._session = None
                self._baseline_weight_g = measured_weight
                self._current_weight_g = measured_weight
                return [CabinetUpdate("alert_restored", event_id=session.event_id)]
        updates = self._expire(now)
        if self._registering:
            return updates
        self._current_weight_g = measured_weight

        if isinstance(self._session, (_Taking, _Alert)):
            return updates
        if measured_weight is None:
            return updates
        if self._baseline_weight_g is None:
            self._baseline_weight_g = measured_weight
            return updates

        weight_diff_g = self._baseline_weight_g - measured_weight
        if weight_diff_g > self._threshold_g:
            event_id = self._create_event(
                "unauthorized_removal", weight_diff_g
            )
            self._session = _Alert(
                event_id, now + SELF_REPORT_SECONDS, weight_diff_g,
                self._baseline_weight_g, measured_weight
            )
            updates.append(
                CabinetUpdate(
                    "alert", weight_diff_g=weight_diff_g, event_id=event_id
                )
            )
        elif weight_diff_g < -self._threshold_g:
            updates.append(
                CabinetUpdate("weight_increased", weight_diff_g=weight_diff_g)
            )
        else:
            return updates

        self._baseline_weight_g = measured_weight
        return updates

    def press_button(self, button_id: str) -> list[CabinetUpdate]:
        self._sync_registration()
        updates = self._expire(self._clock())
        session = self._session
        if self._registering or not isinstance(session, _Alert):
            return updates

        user = self._find_user(button_id=button_id)
        if user is None:
            updates.append(
                CabinetUpdate("unknown_button", event_id=session.event_id)
            )
            return updates

        if session.last_weight_g is None or session.invalidated:
            return updates
        delta = session.start_weight_g - session.last_weight_g
        if delta <= self._threshold_g:
            return updates
        self._refresh_event_weight(session.event_id, delta)
        update = self._settle_purchase(
            user,
            delta,
            f"self-report:{session.event_id}",
            session.event_id,
        )
        self._baseline_weight_g = session.last_weight_g
        self._session = None
        updates.append(update)
        return updates

    def tick(self) -> list[CabinetUpdate]:
        self._sync_registration()
        return self._expire(self._clock())

    def _sync_registration(
        self, connection: sqlite3.Connection | None = None
    ) -> None:
        if connection is None:
            with closing(connect_database(self._database_path)) as connection:
                self._sync_registration(connection)
            return

        mode = connection.execute(
            "SELECT mode FROM scale_state WHERE id = 1"
        ).fetchone()[0]
        registering = mode == "register"
        if registering == self._registering:
            return

        self._registering = registering
        self._current_weight_g = None
        self._baseline_weight_g = None
        # Registration changes would contaminate an in-progress weigh-in.
        # Registration may contaminate the delta of an open alert.
        if isinstance(self._session, _Taking):
            self._session = None
        elif isinstance(self._session, _Alert):
            self._session.invalidated = True

    def _expire(self, now: float) -> list[CabinetUpdate]:
        session = self._session
        if session is None or now < session.deadline:
            return []

        if isinstance(session, _Alert):
            delta = (session.start_weight_g - session.last_weight_g
                     if session.last_weight_g is not None and not self._registering and not session.invalidated else None)
            if delta is not None and delta <= self._threshold_g:
                delta = None
            names = settle_loss(session.event_id, delta, database_path=self._database_path)
            update = CabinetUpdate("unclaimed", weight_diff_g=delta,
                                   event_id=session.event_id, product_names=names)
            self._baseline_weight_g = session.last_weight_g if not self._registering else None
            self._current_weight_g = self._baseline_weight_g
        else:
            update = self._finish_take(session)
            self._baseline_weight_g = session.last_weight_g
            self._current_weight_g = session.last_weight_g

        self._session = None
        return [update]

    def _finish_take(self, session: _Taking) -> CabinetUpdate:
        user = session.user
        if session.last_weight_g is None:
            return self._pending_review(
                user, None, "stable_weight_unavailable"
            )

        weight_diff_g = session.start_weight_g - session.last_weight_g
        if weight_diff_g > self._threshold_g:
            return self._settle_purchase(
                user, weight_diff_g, session.request_id
            )
        if weight_diff_g < -self._threshold_g:
            try:
                _, amount, names = recognize_return(session.request_id, user["id"], -weight_diff_g,
                                                      database_path=self._database_path)
                return CabinetUpdate("returned", user["id"], user["name"], weight_diff_g,
                                     product_names=names, amount=amount)
            except (ValueError, sqlite3.Error):
                return self._pending_review(user, weight_diff_g, "return_needs_review")
        return CabinetUpdate(
            "no_purchase", user["id"], user["name"], weight_diff_g
        )

    def _settle_purchase(
        self,
        user: sqlite3.Row,
        weight_diff_g: float,
        request_id: str,
        event_id: int | None = None,
    ) -> CabinetUpdate:
        with closing(connect_database(self._database_path)) as connection:
            candidates = find_available_candidates(connection, weight_diff_g)

        if len(candidates) != 1:
            reason = (
                "multiple_candidates"
                if candidates
                else "no_available_candidate"
            )
            return self._pending_review(user, weight_diff_g, reason, event_id)

        products = candidates[0]["products"]
        quantities = Counter(product["id"] for product in products)
        try:
            _, amount = record_purchase(
                request_id,
                user["id"],
                quantities,
                event_id=event_id,
                database_path=self._database_path,
            )
        except (ValueError, sqlite3.Error):
            return self._pending_review(
                user, weight_diff_g, "purchase_failed", event_id
            )

        return CabinetUpdate(
            "purchased",
            user_id=user["id"],
            user_name=user["name"],
            weight_diff_g=weight_diff_g,
            event_id=event_id,
            product_names=tuple(product["name"] for product in products),
            amount=amount,
        )

    def _pending_review(
        self,
        user: sqlite3.Row,
        weight_diff_g: float | None,
        reason: str,
        event_id: int | None = None,
    ) -> CabinetUpdate:
        if event_id is None:
            event_id = self._create_event(
                "pending_review", weight_diff_g, user["id"], reason
            )
        else:
            self._update_event(event_id, "pending", user["id"], reason)
        return CabinetUpdate(
            "pending_review", user["id"], user["name"], weight_diff_g, event_id
        )

    def _find_user(
        self, *, rfid_uid: str | None = None, button_id: str | None = None
    ) -> sqlite3.Row | None:
        with closing(connect_database(self._database_path)) as connection:
            rows = connection.execute(
                "SELECT u.id, u.name FROM users u "
                "WHERE u.rfid_uid = ? OR u.button_id = ? "
                "OR EXISTS (SELECT 1 FROM rfid_cards c "
                "WHERE c.user_id = u.id AND c.rfid_uid = ?)",
                (rfid_uid, button_id, rfid_uid),
            ).fetchall()
            return rows[0] if len(rows) == 1 else None

    def _create_event(
        self,
        event_type: str,
        weight_diff_g: float | None,
        user_id: int | None = None,
        reason: str | None = None,
    ) -> int:
        with (
            closing(connect_database(self._database_path)) as connection,
            connection,
        ):
            event_id = connection.execute(
                """
                INSERT INTO events
                    (event_type, status, user_id, weight_diff_g, reason)
                VALUES (?, 'pending', ?, ?, ?)
                """,
                (event_type, user_id, weight_diff_g, reason),
            ).lastrowid
            assert event_id is not None
            return event_id

    def _refresh_event_weight(self, event_id, delta):
        with closing(connect_database(self._database_path)) as connection, connection:
            connection.execute("UPDATE events SET weight_diff_g=? WHERE id=? AND status='pending'", (delta, event_id))

    def _update_event(
        self, event_id: int, status: str, user_id: int | None, reason: str
    ) -> None:
        with (
            closing(connect_database(self._database_path)) as connection,
            connection,
        ):
            connection.execute(
                """
                UPDATE events SET status = ?, user_id = ?, reason = ?
                WHERE id = ? AND status = 'pending'
                """,
                (status, user_id, reason, event_id),
            )
