"""Global test setup."""

import asyncio
import sys

if sys.platform == "win32":
    # psycopg async cannot run on the default ProactorEventLoop.
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
