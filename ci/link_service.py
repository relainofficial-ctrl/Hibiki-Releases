"""Disposable CI service with synthetic data. No Discord login."""
import asyncio,sys
from pathlib import Path
from bot.db import Database
from bot.publisher import Publisher
from bot.profile.store import Profiles
from bot.seasons.store import Seasons

async def main():
    db=Database(Path("/var/lib/hibiki-ci/fixture.db"))
    await db.initialize(12)
    p=Publisher(db,12,Path("/etc/hibiki-ci/signers"))
    p.boot()
    await Profiles(db,12).initialize()
    await Seasons(db,12).initialize()
    import tempfile
    with tempfile.TemporaryDirectory():pass
    await p.listen(int(sys.argv[1]),Path("/run/hibiki-link/content.sock"))
    await p.server.serve_forever()
asyncio.run(main())

