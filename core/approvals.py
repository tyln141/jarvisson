"""Approval broker: asks the user (HUD) and fails closed on any problem."""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from typing import Awaitable, Callable


@dataclass(frozen=True)
class ApprovalRequest:
    tool: str
    risk: str
    title: str
    detail: str
    request_id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    created_at: float = field(default_factory=time.time)


Requester = Callable[[ApprovalRequest], Awaitable[bool]]

# Time a person has to notice the HUD dialog and click ONAYLA (fail-closed on expiry).
DEFAULT_TIMEOUT_S = 120.0


class ApprovalBroker:
    """``request`` returns True only on an explicit approval."""

    def __init__(self, requester: Requester | None = None, *,
                 timeout_s: float = DEFAULT_TIMEOUT_S) -> None:
        self.requester = requester
        self.timeout_s = timeout_s
        self._pending: dict[str, tuple[asyncio.AbstractEventLoop, asyncio.Future]] = {}
        self._reasons: dict[str, str] = {}

    def pop_reason(self, request_id: str) -> str:
        """Why ``request`` ended as it did (consumed once; "" if unknown).

        One of: approved, denied, timeout, cancelled, no_requester,
        ``requester_error:<ExceptionType>``.  Only the exception *type* is kept,
        never its message (which could carry sensitive text).
        """
        return self._reasons.pop(request_id, "")

    async def request(self, req: ApprovalRequest) -> bool:
        if self.requester is None:
            self._reasons[req.request_id] = "no_requester"
            return False  # no way to ask -> deny
        loop = asyncio.get_running_loop()
        task = asyncio.ensure_future(self.requester(req))
        self._pending[req.request_id] = (loop, task)
        try:
            approved = bool(await asyncio.wait_for(task, self.timeout_s))
            self._reasons[req.request_id] = "approved" if approved else "denied"
            return approved
        except asyncio.TimeoutError:
            self._reasons[req.request_id] = "timeout"
            return False
        except asyncio.CancelledError:
            current = asyncio.current_task()
            if current is not None and current.cancelling():
                # The caller itself is being cancelled: propagate, do not swallow.
                task.cancel()
                raise
            self._reasons[req.request_id] = "cancelled"
            return False  # only the approval was cancelled (Emergency Stop)
        except Exception as exc:
            self._reasons[req.request_id] = f"requester_error:{type(exc).__name__}"
            return False
        finally:
            self._pending.pop(req.request_id, None)

    def cancel_all(self) -> int:
        """Deny every pending approval (Emergency Stop). Safe from any thread."""
        count = 0
        for loop, task in list(self._pending.values()):
            try:
                loop.call_soon_threadsafe(task.cancel)
                count += 1
            except RuntimeError:
                pass
        return count
