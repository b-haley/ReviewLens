import asyncio


def pytest_asyncio_loop_factories():
    # Psycopg requires SelectorEventLoop for async connections on Windows.
    return {"selector": asyncio.SelectorEventLoop}
