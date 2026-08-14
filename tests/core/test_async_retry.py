import asyncio

import pytest
from pymongo.errors import ConnectionFailure

from app.core.async_retry import async_retry


@pytest.mark.asyncio
async def test_连接异常前两次失败第三次成功并使用指数退避(monkeypatch):
    次数 = 0
    延迟 = []

    async def 假操作():
        nonlocal 次数
        次数 += 1
        if 次数 < 3:
            raise ConnectionFailure("连接失败")
        return "成功"

    async def 假睡眠(秒数):
        延迟.append(秒数)

    monkeypatch.setattr(asyncio, "sleep", 假睡眠)

    结果 = await async_retry(假操作, (ConnectionFailure,), 3, 1, "测试操作")

    assert 结果 == "成功"
    assert 次数 == 3
    assert 延迟 == [1, 2]


@pytest.mark.asyncio
async def test_业务异常不会重试():
    次数 = 0

    async def 假操作():
        nonlocal 次数
        次数 += 1
        raise ValueError("业务错误")

    with pytest.raises(ValueError, match="业务错误"):
        await async_retry(假操作, (ConnectionFailure,), 3, 1, "测试操作")

    assert 次数 == 1


@pytest.mark.asyncio
async def test_达到尝试上限时抛出最后一次连接异常(monkeypatch):
    异常 = [ConnectionFailure("第一次"), ConnectionFailure("第二次")]
    次数 = 0

    async def 假操作():
        nonlocal 次数
        当前异常 = 异常[次数]
        次数 += 1
        raise 当前异常

    async def 假睡眠(_):
        return None

    monkeypatch.setattr(asyncio, "sleep", 假睡眠)

    with pytest.raises(ConnectionFailure, match="第二次"):
        await async_retry(假操作, (ConnectionFailure,), 2, 1, "测试操作")

    assert 次数 == 2


@pytest.mark.asyncio
async def test_尝试次数小于一时抛出中文参数错误():
    async def 假操作():
        return "成功"

    with pytest.raises(ValueError, match="尝试次数"):
        await async_retry(假操作, (ConnectionFailure,), 0, 1, "测试操作")


@pytest.mark.asyncio
async def test_初始延迟小于零时抛出中文参数错误():
    async def 假操作():
        return "成功"

    with pytest.raises(ValueError, match="初始延迟"):
        await async_retry(假操作, (ConnectionFailure,), 1, -1, "测试操作")
