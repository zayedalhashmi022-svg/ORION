"""Local ORION G2 helper. Outbound HTTPS only; no inbound ports, no arbitrary commands."""
import argparse
import concurrent.futures
import ctypes
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import socket
import ssl
import subprocess
import time
import urllib.parse
import urllib.request
import webbrowser

ROOT=Path(__file__).resolve().parent
CFG=ROOT/"settings.json"
DEFAULT={"backend":"https://orion-j9u6.onrender.com","agent_token":"","role":"pc",
         "wake_mac":"","wake_broadcast":"255.255.255.255",
         "k1_url":"","k1_api_key":"",
         "bambu_ip":"","bambu_serial":"","bambu_access_code":"","bambu_ca_file":"",
         "spotify_path":""}


def setup():
    # Never overwrite settings or embed secrets in a package.
    if CFG.exists():
        print("settings.json already exists. Edit it directly."); return
    token=secrets.token_urlsafe(32)
    access=secrets.token_urlsafe(32)
    config=dict(DEFAULT,agent_token=token)
    with CFG.open("x",encoding="utf-8") as f: json.dump(config,f,indent=2)
    print("Add these two values to Render's Environment (keep private):")
    print("G2_AGENT_TOKEN="+token)
    print("G2_ACCESS_TOKEN="+access)
    print("Paste G2_ACCESS_TOKEN into the G2 phone app pairing field, not into a chat.")
    print("Edit settings.json for printer IPs, wake MAC/broadcast and optional Spotify path.")


def read_config():
    c=json.loads(CFG.read_text(encoding="utf-8"))
    assert c["role"] in ("pc","relay")
    url=urllib.parse.urlparse(c["backend"])
    if url.scheme!="https" or not url.hostname or url.username or url.password:
        raise ValueError("Use your own HTTPS ORION cloud origin.")
    if len(c.get("agent_token",""))<24: raise ValueError("Set the agent token.")
    return c


def cloud(c,path,body):
    req=urllib.request.Request(c["backend"].rstrip("/")+path,
          data=json.dumps(body).encode(),headers={"Content-Type":"application/json",
          "Authorization":"Bearer "+c["agent_token"]},method="POST")
    with urllib.request.urlopen(req,timeout=14) as r: return json.load(r)


def wake(c):
    mac=re.sub(r"[:-]","",c.get("wake_mac",""))
    if not re.fullmatch(r"[0-9a-fA-F]{12}",mac):
        return "Set the target PC's Ethernet MAC in helper settings."
    address=ipaddress.ip_address(c.get("wake_broadcast","255.255.255.255"))
    if address.version!=4: return "Use an IPv4 broadcast address."
    packet=b"\xff"*6+bytes.fromhex(mac)*16
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET,socket.SO_BROADCAST,1)
        for _ in range(3):
            s.sendto(packet,(str(address),9));time.sleep(.06)
    return "Wake-on-LAN packet sent. Boot is not confirmed."


def pc_status():
    try:
        import psutil
        return f"PC online | CPU {psutil.cpu_percent(interval=.25):.0f}% | RAM {psutil.virtual_memory().percent:.0f}% | {socket.gethostname()}"
    except ImportError:
        return "PC online | "+socket.gethostname()+" (install psutil for CPU/RAM)"


def key(vk):
    if os.name!="nt": return "Windows PC required."
    ctypes.windll.user32.keybd_event(vk,0,0,0); ctypes.windll.user32.keybd_event(vk,0,2,0)
    return "PC control sent."


def local_url(url):
    p=urllib.parse.urlparse(url)
    if p.scheme not in ("http","https") or not p.hostname or p.username or p.password:
        raise ValueError("Use a LAN printer URL.")
    ip=ipaddress.ip_address(p.hostname)
    if not (ip.is_private or ip.is_loopback): raise ValueError("Use a private LAN printer IP.")
    return url.rstrip("/")


def moonraker_status(data):
    status=data["result"]["status"]; p=status.get("print_stats",{})
    v=status.get("virtual_sdcard",{}); display=status.get("display_status",{})
    state=str(p.get("state","unknown"))
    frac=v.get("progress",display.get("progress"))
    percent=max(0,min(100,float(frac)*100)) if frac is not None else None
    duration=float(p.get("print_duration") or 0)
    extra=""
    if state=="printing" and percent is not None and 1<percent<100 and duration>60:
        left=duration*(100-percent)/percent/60
        extra=f" | ~{round(left)}m left (estimate)"
    hot=status.get("extruder",{}).get("temperature")
    if hot is not None: extra+=f" | nozzle {round(float(hot))}C"
    return f"K1: {state}"+(f" {percent:.0f}%" if percent is not None and state in ("printing","paused","complete") else "")+extra


def k1(c):
    if not c.get("k1_url"): return "K1: not configured"
    url=local_url(c["k1_url"])+"/printer/objects/query?webhooks&virtual_sdcard&print_stats&display_status&extruder"
    headers={}
    if c.get("k1_api_key"): headers["X-Api-Key"]=c["k1_api_key"]
    with urllib.request.urlopen(urllib.request.Request(url,headers=headers),timeout=4) as r:
        return moonraker_status(json.load(r))


def bambu_summary(report):
    state=str(report.get("gcode_state","unknown"))
    out=f"Bambu: {state}"
    pct=report.get("mc_percent"); mins=report.get("mc_remaining_time")
    if isinstance(pct,(int,float)): out+=f" {pct:.0f}%"
    if isinstance(mins,(int,float)) and state.upper() in ("RUNNING","PAUSE","PAUSED"): out+=f" | {mins:.0f}m left"
    if report.get("nozzle_temper") is not None: out+=f" | nozzle {float(report['nozzle_temper']):.0f}C"
    return out


def bambu(c):
    ip=c.get("bambu_ip","");serial=c.get("bambu_serial","");code=c.get("bambu_access_code","")
    if not ip or not serial or not code: return "Bambu: not configured"
    if not ipaddress.ip_address(ip).is_private or not re.fullmatch(r"[A-Za-z0-9_-]+",serial): raise ValueError("Invalid LAN printer config")
    cafile=c.get("bambu_ca_file","")
    if not cafile: return "Bambu: add the printer's trusted TLS certificate to settings"
    import paho.mqtt.client as mqtt
    import threading
    status={}; ready=threading.Event()
    client=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,client_id="orion-monitor-"+secrets.token_hex(4))
    client.username_pw_set("bblp",code)
    context=ssl.create_default_context(cafile=cafile);context.check_hostname=False
    client.tls_set_context(context)
    def on_connect(cl,userdata,flags,rc,properties):
        if rc==0:
            cl.subscribe(f"device/{serial}/report")
    def on_subscribe(cl,userdata,mid,reason_codes,properties):
        cl.publish(f"device/{serial}/request",json.dumps({"pushing":{"sequence_id":"0","command":"pushall"}}),qos=0)
    def on_message(cl,userdata,msg):
        try:
            p=json.loads(msg.payload).get("print",{})
            if isinstance(p,dict): status.update(p)
            if "gcode_state" in status: ready.set()
        except (ValueError,TypeError): pass
    client.on_connect=on_connect;client.on_subscribe=on_subscribe;client.on_message=on_message
    client.connect(ip,8883,keepalive=15);client.loop_start()
    try:
        if not ready.wait(5): return "Bambu: no LAN status (check firmware/LAN settings)"
        return bambu_summary(status)
    finally:
        client.disconnect();client.loop_stop()


def printer_status(c):
    def safe(f,name):
        try:return f(c)
        except Exception:return name+": offline / API unavailable"
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        a=pool.submit(safe,k1,"K1");b=pool.submit(safe,bambu,"Bambu")
        return a.result()+"\n"+b.result()


def execute(c,cmd):
    if cmd=="wake_pc": return wake(c)
    if cmd=="printer_status": return printer_status(c)
    if c["role"]!="pc":return "This helper is configured as a wake relay."
    if cmd=="pc_status": return pc_status()
    keys={"volume_up":0xAF,"volume_down":0xAE,"volume_mute":0xAD,
          "media_play":0xB3,"media_next":0xB0,"media_prev":0xB1}
    if cmd in keys: return key(keys[cmd])
    if cmd=="open_browser": webbrowser.open("about:blank");return "Browser opened."
    if os.name!="nt": return "This PC control requires Windows."
    if cmd=="open_notepad": subprocess.Popen(["notepad.exe"]);return "Notepad opened."
    if cmd=="open_spotify":
        p=c.get("spotify_path","")
        if p and Path(p).is_file(): subprocess.Popen([p]);return "Spotify opened."
        os.startfile("spotify:");return "Spotify launch requested."
    if cmd=="lock_pc":
        ctypes.windll.user32.LockWorkStation();return "PC lock requested."
    return "Command refused."


def run(c):
    print("ORION G2 helper active:",c["role"],"(Ctrl+C to stop)")
    while True:
        try:
            job=cloud(c,"/g2/agent/poll",{"role":c["role"]}).get("job")
            if job:
                try: reply=execute(c,str(job["cmd"]))
                except Exception: reply="Local action failed. Check helper settings."
                cloud(c,"/g2/agent/result",{"id":job["id"],"role":c["role"],"reply":reply})
            time.sleep(2)
        except KeyboardInterrupt: return
        except Exception: time.sleep(5)


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--setup",action="store_true");args=p.parse_args()
    if args.setup: setup()
    else: run(read_config())
