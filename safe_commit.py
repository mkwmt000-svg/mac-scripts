#!/usr/bin/env python3
"""safe_commit: shadow implementation of executor-role DR round 3 "minimum 1 move".

Single-writer write gate:
  - runtime-owned idempotency key = sha256(task_id, target, epoch, step)
  - intent log (JSONL, append + fsync) written BEFORE the mutation
  - expected_prev_hash optimistic lock -> STALE rejection (stale-value carryover)
  - tmp write -> fsync -> atomic rename (same directory) -> dir fsync
  - verify-before-retry: an INTENT without COMMITTED is reconciled against
    the actual target hash instead of blindly re-applying
  - deterministic invariants: zero-byte prohibition, line-count collapse
  - artifact_digest issued only after post-write re-read verification

Shadow only: importing/running this module changes no existing file.
Callers opt in per write. No network, no deletion of user files
(tmp files it creates itself are cleaned up on failure).
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

ABSENT = "ABSENT"


class SafeCommitError(Exception):
    code = "ERROR"


class StaleState(SafeCommitError):
    code = "STALE_STATE"


class InvariantViolation(SafeCommitError):
    code = "INVARIANT_VIOLATION"


class IdempotencyConflict(SafeCommitError):
    code = "IDEMPOTENCY_CONFLICT"


@dataclass
class CommitResult:
    status: str  # COMMITTED | DUPLICATE | RECOVERED
    operation_id: str
    target: str
    prev_hash: str
    new_hash: str
    artifact_digest: str
    bytes_written: int
    lines: int


def operation_id(task_id: str, target: str, epoch, step) -> str:
    """Deterministic runtime-owned idempotency key (never model-generated)."""
    material = "\x1f".join([str(task_id), str(target), str(epoch), str(step)])
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_hash(path: Path) -> str:
    if not path.exists():
        return ABSENT
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _fsync_dir(dir_path: Path) -> None:
    fd = os.open(str(dir_path), os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _count_lines(data: bytes) -> int:
    if not data:
        return 0
    return data.count(b"\n") + (0 if data.endswith(b"\n") else 1)


class SafeCommit:
    def __init__(self, intent_log: str | Path):
        self.intent_log = Path(intent_log)
        self.intent_log.parent.mkdir(parents=True, exist_ok=True)

    # ---- intent log -----------------------------------------------------
    def _append_log(self, record: dict) -> None:
        record = {"ts": time.time(), **record}
        line = json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n"
        with open(self.intent_log, "a", encoding="utf-8") as f:
            f.write(line)
            f.flush()
            os.fsync(f.fileno())

    def _read_log(self) -> list[dict]:
        if not self.intent_log.exists():
            return []
        records = []
        for raw in self.intent_log.read_text(encoding="utf-8").splitlines():
            raw = raw.strip()
            if not raw:
                continue
            try:
                records.append(json.loads(raw))
            except json.JSONDecodeError:
                # A torn last line (crash mid-append) must not brick the gate;
                # it carries no COMMITTED proof, so verify-before-retry rules.
                continue
        return records

    def _prior(self, op_id: str) -> tuple[dict | None, dict | None]:
        intent = committed = None
        for rec in self._read_log():
            if rec.get("operation_id") != op_id:
                continue
            if rec.get("event") == "INTENT":
                intent = rec
            elif rec.get("event") == "COMMITTED":
                committed = rec
        return intent, committed

    # ---- main entry -----------------------------------------------------
    def commit(
        self,
        *,
        task_id: str,
        target: str | Path,
        content: bytes | str,
        epoch,
        step,
        expected_prev_hash: str | None = None,
        allow_empty: bool = False,
        allow_line_drop: bool = False,
        max_line_drop_ratio: float = 0.20,
        min_prev_lines_for_drop_check: int = 10,
        expect_json: bool = False,
    ) -> CommitResult:
        target_path = Path(target)
        data = content.encode("utf-8") if isinstance(content, str) else bytes(content)
        op_id = operation_id(task_id, str(target_path), epoch, step)
        new_hash = sha256_bytes(data)

        lock_path = self.intent_log.with_suffix(self.intent_log.suffix + ".lock")
        with open(lock_path, "a+") as lock_file:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            try:
                return self._commit_locked(
                    op_id=op_id,
                    task_id=task_id,
                    target_path=target_path,
                    data=data,
                    new_hash=new_hash,
                    epoch=epoch,
                    step=step,
                    expected_prev_hash=expected_prev_hash,
                    allow_empty=allow_empty,
                    allow_line_drop=allow_line_drop,
                    max_line_drop_ratio=max_line_drop_ratio,
                    min_prev_lines_for_drop_check=min_prev_lines_for_drop_check,
                    expect_json=expect_json,
                )
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)

    def _reject(self, op_id: str, target_path: Path, exc: SafeCommitError):
        self._append_log(
            {
                "event": "REJECTED",
                "operation_id": op_id,
                "target": str(target_path),
                "code": exc.code,
                "detail": str(exc),
            }
        )
        raise exc

    def _commit_locked(self, *, op_id, task_id, target_path, data, new_hash,
                       epoch, step, expected_prev_hash, allow_empty,
                       allow_line_drop, max_line_drop_ratio,
                       min_prev_lines_for_drop_check, expect_json) -> CommitResult:
        intent, committed = self._prior(op_id)
        current_hash = file_hash(target_path)

        # 1. Idempotency: already committed -> return cached proof, no rewrite.
        if committed is not None:
            if committed.get("new_hash") != new_hash:
                self._reject(op_id, target_path, IdempotencyConflict(
                    "operation_id already committed with different content"))
            return CommitResult(
                status="DUPLICATE",
                operation_id=op_id,
                target=str(target_path),
                prev_hash=committed.get("prev_hash", ABSENT),
                new_hash=new_hash,
                artifact_digest=f"sha256:{new_hash}",
                bytes_written=len(data),
                lines=_count_lines(data),
            )

        # 2. Verify-before-retry: INTENT exists but no COMMITTED (crash /
        #    late commit / lost response). Reconcile with the real target.
        recovered = False
        if intent is not None:
            if intent.get("new_hash") != new_hash:
                self._reject(op_id, target_path, IdempotencyConflict(
                    "operation_id has pending intent with different content"))
            if current_hash == new_hash:
                # The write actually landed; only the COMMITTED record was lost.
                self._append_log({
                    "event": "COMMITTED", "operation_id": op_id,
                    "target": str(target_path),
                    "prev_hash": intent.get("prev_hash", ABSENT),
                    "new_hash": new_hash, "recovered": True,
                })
                return CommitResult(
                    status="RECOVERED", operation_id=op_id,
                    target=str(target_path),
                    prev_hash=intent.get("prev_hash", ABSENT),
                    new_hash=new_hash, artifact_digest=f"sha256:{new_hash}",
                    bytes_written=len(data), lines=_count_lines(data),
                )
            if current_hash != intent.get("prev_hash"):
                self._reject(op_id, target_path, StaleState(
                    "pending intent but target matches neither prev nor new hash"))
            recovered = True  # target still at prev: safe to resume the write

        # 3. Optimistic lock: stale-value carryover is refused, never merged.
        if expected_prev_hash is not None and current_hash != expected_prev_hash:
            self._reject(op_id, target_path, StaleState(
                f"expected_prev_hash={expected_prev_hash} actual={current_hash}"))

        # 4. Deterministic invariants (no LLM as judge).
        if len(data) == 0 and not allow_empty:
            self._reject(op_id, target_path,
                         InvariantViolation("zero-byte content prohibited"))
        if expect_json:
            try:
                json.loads(data.decode("utf-8"))
            except (ValueError, UnicodeDecodeError) as e:
                self._reject(op_id, target_path,
                             InvariantViolation(f"content is not valid JSON: {e}"))
        if target_path.exists() and not allow_line_drop:
            prev_lines = _count_lines(target_path.read_bytes())
            new_lines = _count_lines(data)
            if (prev_lines >= min_prev_lines_for_drop_check
                    and new_lines < prev_lines * (1.0 - max_line_drop_ratio)):
                self._reject(op_id, target_path, InvariantViolation(
                    f"line count collapse: {prev_lines} -> {new_lines} "
                    f"(>{max_line_drop_ratio:.0%} drop)"))

        # 5. Intent first (fsync), then atomic write.
        if not recovered:
            self._append_log({
                "event": "INTENT", "operation_id": op_id, "task_id": str(task_id),
                "target": str(target_path), "epoch": epoch, "step": step,
                "prev_hash": current_hash, "new_hash": new_hash,
                "bytes": len(data),
            })

        target_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = target_path.with_name(
            f".{target_path.name}.safe_commit.{op_id[:12]}.tmp")
        try:
            with open(tmp_path, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, target_path)  # atomic, same directory
            _fsync_dir(target_path.parent)
        except BaseException:
            try:
                if tmp_path.exists():
                    tmp_path.unlink()
            except OSError:
                pass
            raise

        # 6. Post-write verification against the real artifact.
        actual_hash = file_hash(target_path)
        if actual_hash != new_hash:
            self._reject(op_id, target_path, InvariantViolation(
                f"post-write hash mismatch: expected {new_hash} actual {actual_hash}"))
        if target_path.stat().st_size == 0 and not allow_empty:
            self._reject(op_id, target_path,
                         InvariantViolation("post-write zero-byte artifact"))

        self._append_log({
            "event": "COMMITTED", "operation_id": op_id,
            "target": str(target_path), "prev_hash": current_hash,
            "new_hash": new_hash, "recovered": recovered,
        })
        return CommitResult(
            status="RECOVERED" if recovered else "COMMITTED",
            operation_id=op_id, target=str(target_path),
            prev_hash=current_hash, new_hash=new_hash,
            artifact_digest=f"sha256:{new_hash}",
            bytes_written=len(data), lines=_count_lines(data),
        )


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="safe_commit shadow write gate")
    p.add_argument("--task-id", required=True)
    p.add_argument("--target", required=True)
    p.add_argument("--epoch", required=True)
    p.add_argument("--step", required=True)
    p.add_argument("--intent-log", required=True)
    p.add_argument("--content-file", required=True,
                   help="file whose bytes become the new target content")
    p.add_argument("--expected-prev-hash", default=None,
                   help="sha256 hex, or ABSENT for a new file")
    p.add_argument("--allow-empty", action="store_true")
    p.add_argument("--allow-line-drop", action="store_true")
    p.add_argument("--expect-json", action="store_true")
    args = p.parse_args(argv)

    data = Path(args.content_file).read_bytes()
    gate = SafeCommit(args.intent_log)
    try:
        result = gate.commit(
            task_id=args.task_id, target=args.target, content=data,
            epoch=args.epoch, step=args.step,
            expected_prev_hash=args.expected_prev_hash,
            allow_empty=args.allow_empty,
            allow_line_drop=args.allow_line_drop,
            expect_json=args.expect_json,
        )
    except SafeCommitError as e:
        print(json.dumps({"status": e.code, "detail": str(e)}))
        return 1
    print(json.dumps(asdict(result)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
