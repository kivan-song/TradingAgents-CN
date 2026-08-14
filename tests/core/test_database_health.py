import asyncio

from fastapi import Response

from app.core import database
from app.core.config import Settings
from app.routers import health


def test_就绪检查在MongoDB不健康时返回服务不可用(monkeypatch):
    async def 不健康的数据库状态():
        return {
            "mongodb": {"status": "unhealthy", "details": {"error": "连接失败"}},
            "redis": {"status": "healthy", "details": {"ping": True}},
        }

    monkeypatch.setattr(health, "get_database_health", 不健康的数据库状态)
    response = Response()

    result = asyncio.run(health.readyz(response))

    assert response.status_code == 503
    assert result == {
        "ready": False,
        "dependencies": {
            "mongodb": {"status": "unhealthy", "details": {"error": "连接失败"}},
            "redis": {"status": "healthy", "details": {"ping": True}},
        },
    }


def test_就绪检查在全部依赖健康时返回成功(monkeypatch):
    async def 健康的数据库状态():
        return {
            "mongodb": {"status": "healthy", "details": {"ping": {"ok": 1}}},
            "redis": {"status": "healthy", "details": {"ping": True}},
        }

    monkeypatch.setattr(health, "get_database_health", 健康的数据库状态)
    response = Response()

    result = asyncio.run(health.readyz(response))

    assert response.status_code == 200
    assert result == {
        "ready": True,
        "dependencies": {
            "mongodb": {"status": "healthy", "details": {"ping": {"ok": 1}}},
            "redis": {"status": "healthy", "details": {"ping": True}},
        },
    }


def test_MongoDB韧性配置使用规定的默认值():
    settings = Settings(_env_file=None)

    assert settings.MONGO_SERVER_SELECTION_TIMEOUT_MS == 30000
    assert settings.MONGO_RETRY_ATTEMPTS == 4
    assert settings.MONGO_RETRY_BACKOFF_SECONDS == 1.0


def test_异步MongoDB客户端启用读写重试(monkeypatch):
    captured = {}

    class 伪异步管理命令:
        async def command(self, _命令):
            return {"ok": 1}

    class 伪异步客户端:
        def __init__(self, *_参数, **参数):
            captured.update(参数)
            self.admin = 伪异步管理命令()

        def __getitem__(self, _数据库名):
            return object()

    monkeypatch.setattr(database, "AsyncIOMotorClient", 伪异步客户端)

    asyncio.run(database.DatabaseManager().init_mongodb())

    assert captured["retryReads"] is True
    assert captured["retryWrites"] is True


def test_同步MongoDB客户端启用读写重试(monkeypatch):
    captured = {}

    class 伪同步客户端:
        def __init__(self, *_参数, **参数):
            captured.update(参数)

        def __getitem__(self, _数据库名):
            return object()

    monkeypatch.setattr(database, "MongoClient", 伪同步客户端)
    monkeypatch.setattr(database, "_sync_mongo_client", None)
    monkeypatch.setattr(database, "_sync_mongo_db", None)

    database.get_mongo_db_sync()

    assert captured["retryReads"] is True
    assert captured["retryWrites"] is True


def test_就绪检查在缺失Redis状态时返回服务不可用(monkeypatch):
    async def 缺失Redis状态的数据库状态():
        return {
            "mongodb": {"status": "healthy", "details": {"ping": {"ok": 1}}},
        }

    monkeypatch.setattr(health, "get_database_health", 缺失Redis状态的数据库状态)
    response = Response()

    result = asyncio.run(health.readyz(response))

    assert response.status_code == 503
    assert result == {
        "ready": False,
        "dependencies": {
            "mongodb": {"status": "healthy", "details": {"ping": {"ok": 1}}},
        },
    }


def test_就绪检查在缺失MongoDB状态时返回服务不可用(monkeypatch):
    async def 缺失MongoDB状态的数据库状态():
        return {
            "redis": {"status": "healthy", "details": {"ping": True}},
        }

    monkeypatch.setattr(health, "get_database_health", 缺失MongoDB状态的数据库状态)
    response = Response()

    result = asyncio.run(health.readyz(response))

    assert response.status_code == 503
    assert result == {
        "ready": False,
        "dependencies": {
            "redis": {"status": "healthy", "details": {"ping": True}},
        },
    }
