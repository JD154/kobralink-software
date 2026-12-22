"""Capture a private KlipperScreen session and serve one display."""
import json, os, socket, subprocess, sys, tempfile, time
from pathlib import Path
from display_link import LinkStats, rgb565, serve

def display(tmp,host,port,key):
    import gi
    gi.require_version("Gdk","3.0")
    gi.require_version("Gtk","3.0")
    from gi.repository import Gtk,Gdk,GdkPixbuf  # noqa: F401 - initialize GTK before screen capture
    log=tmp/"screen.log"
    app=Path(__file__).resolve().parent
    parent,child=socket.socketpair(socket.AF_UNIX,socket.SOCK_DGRAM)
    with parent,child,(tmp/"screen.out").open("wb") as out:
        parent.settimeout(3)
        proc=subprocess.Popen([sys.executable,str(app/"navigation.py"),str(child.fileno()),
                               "-c",str(app/"KlipperScreen.conf"),"-l",str(log)],
                              pass_fds=(child.fileno(),),stdout=out,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL)
        child.close()
        try:
            for _ in range(50):
                if proc.poll() is not None:raise RuntimeError("KlipperScreen failed to start")
                if log.exists() and "Current panel hierarchy:" in log.read_text(errors="replace"):
                    time.sleep(1)
                    break
                time.sleep(.5)
            else: raise RuntimeError("Interface unavailable")
            root=Gdk.get_default_root_window()
            if (root.get_width(),root.get_height())!=(480,360):raise RuntimeError("Unexpected display geometry")
            previous=None
            def control(packet):
                nonlocal previous
                # Keep the encoder counters separate from the link sample.
                parent.send(packet+stats.sample)
                answer=parent.recv(128)
                if answer[1:2] in (b'\xff',b'\xfe'):
                    if answer[2]:stats.command=answer[2]
                    stats.printing=bool(answer[3])
                    if answer[1]==254:
                        if stats.has_light:stats.light_command=max(stats.light_command,answer[4])
                        answer=answer[:1]+answer[5:]
                    else:answer=answer[:1]+answer[4:]
                state=answer[1:].decode("ascii")
                if not state.startswith("idle ") and state!=previous:
                    print("NAV",state,flush=True)
                previous=state
                return answer[0]
            cached=None
            def picture():
                nonlocal cached
                if proc.poll() is not None:raise RuntimeError("KlipperScreen closed")
                img=Gdk.pixbuf_get_from_window(root,0,0,480,360)
                raw=img.get_pixels()
                if cached is None or cached[0]!=raw:
                    cached=(raw,rgb565(img.scale_simple(320,240,GdkPixbuf.InterpType.BILINEAR)))
                return cached[1]
            with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as listener:
                listener.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
                listener.bind((host,port))
                listener.listen(1)
                (app/"listening").write_text(str(os.getpid()))
                print("Display bridge ready",flush=True)
                client,_=listener.accept()
            with client:
                client.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
                stats=LinkStats(client)
                serve(client,key,picture,control,stats=stats)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:proc.wait(timeout=5)
                except subprocess.TimeoutExpired:proc.kill();proc.wait()

if __name__=="__main__":
    app=Path(__file__).resolve().parent
    os.umask(0o077)
    for flag in ("connected","listening"):(app/flag).unlink(missing_ok=True)
    try:
        config=json.loads((app/"link.json").read_text())
        os.environ['KOBRALINK_PRINTER']=config['profile']
        if config['profile'] not in ('standard','afc4'):raise ValueError('Unknown printer profile')
        with tempfile.TemporaryDirectory(dir=app) as tmp:
            display(Path(tmp),config["host"],config["port"],(app/"link.key").read_bytes())
    except Exception as exc:
        print("Display bridge closed",type(exc).__name__,flush=True)
        sys.exit(1)
    finally:
        for flag in ("connected","listening"):(app/flag).unlink(missing_ok=True)
