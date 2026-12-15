"""Send instructions to a robot on the live server and wait for each run to end.
Usage: ws_say.py ROBOT "instruction" ["--guide=SECONDS:text"] ["then:next instruction" ...] [--reset]"""
import asyncio
import json
import sys

import aiohttp


async def main():
    robot = sys.argv[1]
    steps = [a for a in sys.argv[2:] if not a.startswith("--")]
    guide = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--guide=")), None)
    async with aiohttp.ClientSession() as s, s.ws_connect("http://localhost:8765/ws") as ws:
        await ws.send_str(json.dumps({"type": "watch", "id": robot}))
        if "--reset" in sys.argv:
            await ws.send_str(json.dumps({"type": "reset", "id": robot}))
        for k, text in enumerate(steps):
            text = text.removeprefix("then:")
            await ws.send_str(json.dumps({"type": "say", "id": robot, "text": text}))
            print(">>", text, flush=True)
            t0 = asyncio.get_event_loop().time()
            sent_guide = False
            while True:
                try:
                    msg = await ws.receive(timeout=1.0)
                except asyncio.TimeoutError:
                    msg = None
                if guide and k == 0 and not sent_guide:
                    secs, gtext = guide.split(":", 1)
                    if asyncio.get_event_loop().time() - t0 > float(secs):
                        await ws.send_str(json.dumps({"type": "say", "id": robot, "text": gtext}))
                        print(">> (mid-task)", gtext, flush=True)
                        sent_guide = True
                if msg is None or msg.type != aiohttp.WSMsgType.TEXT:
                    continue
                e = json.loads(msg.data)
                if e.get("type") == "chat" and e.get("robot") == robot:
                    if e["kind"] == "tool" and e["name"] in ("done", "give_up"):
                        print("   ", e["name"], (e["args"].get("summary") or "")[:300], flush=True)
                    if e["kind"] == "end":
                        print("   END", {k: e.get(k) for k in ("status", "success", "cost", "seconds", "turn", "error")}, flush=True)
                        break


asyncio.run(main())
