import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import TypeVar


结果类型 = TypeVar("结果类型")
日志记录器 = logging.getLogger(__name__)


async def async_retry(
    operation: Callable[[], Awaitable[结果类型]],
    retryable_exceptions: tuple[type[BaseException], ...],
    max_attempts: int,
    initial_delay_seconds: float,
    operation_name: str,
) -> 结果类型:
    """执行异步操作，并仅对指定的连接类异常进行重试。"""
    if max_attempts < 1:
        raise ValueError("尝试次数必须至少为 1")
    if initial_delay_seconds < 0:
        raise ValueError("初始延迟不能小于 0")

    for attempt in range(max_attempts):
        try:
            return await operation()
        except retryable_exceptions as exception:
            日志记录器.warning(
                "异步操作%s第%s次尝试失败，异常类型：%s",
                operation_name,
                attempt + 1,
                type(exception).__name__,
            )
            if attempt == max_attempts - 1:
                raise
            await asyncio.sleep(initial_delay_seconds * (2**attempt))

    raise RuntimeError("异步重试流程未返回结果")
