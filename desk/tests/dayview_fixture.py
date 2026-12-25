"""Made-up events and tasks around the current time, for the desk-day-test server (#day). python3 dayview_fixture.py <data dir>"""
import json
import os
import sys
import time
from datetime import datetime, timedelta

d = sys.argv[1]
os.makedirs(os.path.join(d, "docs", "calendar"), exist_ok=True)
now = datetime.now().replace(second=0, microsecond=0)
iso = lambda x: x.astimezone().isoformat()
ms = lambda x: int(x.timestamp() * 1000)
r = lambda m: now - timedelta(minutes=now.minute % 5) + timedelta(minutes=m)
events = [{"id": "dv1", "title": "Client call", "start": iso(r(80)), "end": iso(r(110)), "location": "Google Meet"},
          {"id": "dv2", "title": "Esperanto lesson review", "start": iso(r(170)), "end": iso(r(200))},
          {"id": "dv3", "title": "Lunch with a friend", "start": iso(r(-120)), "end": iso(r(-60))},
          {"id": "dv4", "title": "Holiday", "start": now.strftime("%Y-%m-%d"), "end": (now + timedelta(days=1)).strftime("%Y-%m-%d"), "allDay": True}]
json.dump({"generated_at": now.strftime("%H:%M"), "events": events}, open(os.path.join(d, "docs", "calendar", "upcoming.json"), "w"))
n = int(time.time() * 1000)
day = (datetime.utcnow() + timedelta(hours=7)).strftime("%Y-%m-%d")
tasks = [{"id": "dvt1", "title": "Finish the blog draft", "status": "doing", "planDate": day, "estMin": 25, "slot": {"start": ms(r(-10)), "min": 25}},
         {"id": "dvt2", "title": "Reply about the workshop date", "status": "notyet", "planDate": day, "estMin": 15},
         {"id": "dvt3", "title": "Find the tax papers", "status": "notyet", "planDate": day, "estMin": 30},
         {"id": "dvt4", "title": "Trip prep: book the hotel", "status": "notyet", "planDate": day, "estAi": 20},
         {"id": "dvt5", "title": "Send the invoice for November", "status": "done", "planDate": day, "estMin": 25, "slot": {"start": ms(r(-40)), "min": 25}}]
for t in tasks:
    t.update(source="manual", createdAt=n - 86400000, updatedAt=n, deleted=False)
json.dump(tasks, open(os.path.join(d, "tasks.json"), "w"))
with open(os.path.join(d, "calendar.js"), "w") as f:  # what server.py's rebuild_feed("calendar") would write
    f.write("window.CAL=%s;\n" % json.dumps({"generated_at": now.strftime("%H:%M"), "events": events}))
