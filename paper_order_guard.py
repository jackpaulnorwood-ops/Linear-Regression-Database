"""Durable, fail-closed order submission for the paper trader."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from types import SimpleNamespace

from alpaca.common.exceptions import APIError


DEFAULT_ORDER_DIRECTORY = Path.home() / ".local/state/q-learning-paper-trader/orders"
TERMINAL_STATUSES = {"filled", "canceled", "expired", "rejected", "manually_verified_absent"}


class PaperOrderGuardError(RuntimeError):
    pass


def order_status(order):
    return str(getattr(order.status, "value", order.status)).lower()


class PaperOrderGuard:
    def __init__(self, client, directory: Path):
        self.client = client
        self.directory = Path(directory)
        missing = []
        parent = self.directory
        while not parent.exists():
            missing.append(parent)
            parent = parent.parent
        for directory in reversed(missing):
            directory.mkdir(mode=0o700, exist_ok=True)
            descriptor = os.open(directory.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)

    def _sync_directory(self):
        descriptor = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)

    def _lookup(self, client_order_id):
        try:
            return self.client.get_order_by_client_id(client_order_id)
        except APIError as error:
            if error.status_code == 404:
                return None
            raise PaperOrderGuardError("Cannot check Alpaca order history; trading halted.") from None
        except Exception:
            raise PaperOrderGuardError("Cannot check Alpaca order history; trading halted.") from None

    def _confirm(self, client_order_id, order):
        destination = self.directory / f"{client_order_id}.confirmed"
        descriptor, temporary = tempfile.mkstemp(dir=self.directory, prefix=".confirmation-")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump({"client_order_id": client_order_id, "order_id": str(order.id),
                           "status": order_status(order)}, handle)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, destination)
            self._sync_directory()
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def reconcile(self):
        pending = False
        for intent in sorted(self.directory.glob("*.intent")):
            client_order_id = intent.stem
            confirmation = self.directory / f"{client_order_id}.confirmed"
            if confirmation.exists():
                try:
                    status = json.loads(confirmation.read_text(encoding="utf-8"))["status"]
                except (OSError, ValueError, KeyError, TypeError):
                    raise PaperOrderGuardError(f"Invalid order record {client_order_id}; trading halted.") from None
                if status in TERMINAL_STATUSES:
                    continue
            order = self._lookup(client_order_id)
            if order is None:
                raise PaperOrderGuardError(
                    f"Order {client_order_id} has an uncertain outcome; "
                    "verify it with Alpaca and reconcile manually before trading."
                )
            self._confirm(client_order_id, order)
            print(f"Reconciled paper order {client_order_id}: {order.status}")
            if order_status(order) not in TERMINAL_STATUSES:
                pending = True
                print(f"Paper order {client_order_id} is still pending; waiting before trading.")
        return pending

    def submit(self, order, bar_timestamp):
        identity = f"{order.symbol}|{order.side.value}|{bar_timestamp}"
        client_order_id = "ql-" + hashlib.sha256(identity.encode()).hexdigest()[:32]
        intent = self.directory / f"{client_order_id}.intent"
        confirmation = self.directory / f"{client_order_id}.confirmed"
        if intent.exists():
            if not confirmation.exists():
                self.reconcile()
            print(f"Paper order {client_order_id} already recorded; skipping.")
            return None

        existing = self._lookup(client_order_id)
        if existing is not None:
            print(f"Paper order {client_order_id} already exists at Alpaca; skipping.")
            return None

        order.client_order_id = client_order_id
        descriptor = os.open(intent, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump({"client_order_id": client_order_id, "symbol": order.symbol,
                       "side": order.side.value, "bar_timestamp": str(bar_timestamp),
                       "quantity": str(order.qty) if order.qty is not None else None,
                       "notional": str(order.notional) if order.notional is not None else None}, handle)
            handle.flush()
            os.fsync(handle.fileno())
        self._sync_directory()
        try:
            submitted = self.client.submit_order(order)
        except Exception:
            submitted = self._lookup(client_order_id)
            if submitted is None:
                raise PaperOrderGuardError(
                    f"Order {client_order_id} has an uncertain outcome; "
                    "verify it with Alpaca and reconcile manually before trading."
                ) from None
        self._confirm(client_order_id, submitted)
        return submitted

    def acknowledge_absent(self, client_order_id):
        if not re.fullmatch(r"ql-[0-9a-f]{32}", client_order_id):
            raise PaperOrderGuardError("Invalid client order ID.")
        if not (self.directory / f"{client_order_id}.intent").is_file():
            raise PaperOrderGuardError("No matching order intent exists.")
        if (self.directory / f"{client_order_id}.confirmed").exists():
            raise PaperOrderGuardError("Order intent is already reconciled.")
        self._confirm(client_order_id, SimpleNamespace(id="manual-review", status="manually_verified_absent"))


def main():
    parser = argparse.ArgumentParser(description="Record a manually verified absent paper order.")
    parser.add_argument("client_order_id")
    parser.add_argument("--confirmed-with-alpaca", action="store_true", required=True)
    args = parser.parse_args()
    with open("/run/lock/paper-trader.lock", "a", encoding="utf-8") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.error("The paper trader is running; retry after it stops.")
        try:
            PaperOrderGuard(None, DEFAULT_ORDER_DIRECTORY).acknowledge_absent(args.client_order_id)
        except PaperOrderGuardError as error:
            parser.error(str(error))
    print(f"Recorded manual reconciliation for {args.client_order_id}.")


if __name__ == "__main__":
    main()