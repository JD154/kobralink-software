"""KobraLink display transport. No GTK or printer dependencies."""
import hmac, os, secrets, select, socket, struct, time
from pathlib import Path
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

def exact(sock, n):
    block=bytearray()
    while len(block)<n:
        piece=sock.recv(n-len(block))
        if not piece:
            raise EOFError("Fin de conexion")
        block.extend(piece)
    return bytes(block)

# Byte lookups and bulk OR avoid a Python loop over every pixel.
_R=bytes(i&248 for i in range(256))
_GH=bytes(i>>5 for i in range(256))
_GL=bytes((i&28)<<3 for i in range(256))
_B=bytes(i>>3 for i in range(256))

def rgb565(image):
    if image.get_n_channels()!=3 or image.get_rowstride()!=960 or image.get_height()!=240:
        raise RuntimeError("Formato inesperado")
    raw=image.get_pixels()
    out=bytearray(153600)
    green=raw[1::3]
    for pos,a,b in ((0,raw[::3].translate(_R),green.translate(_GH)),
                    (1,raw[2::3].translate(_B),green.translate(_GL))):
        out[pos::2]=(int.from_bytes(a,'little')|int.from_bytes(b,'little')).to_bytes(76800,'little')
    return bytes(out)

def runs(frame,previous):
    """Coalesce adjacent dirty 16x8 tiles into a single LCD window."""
    for y in range(30):
        i=y*5120
        band=frame[i:i+5120]
        past=previous[i:i+5120]
        if band==past:continue
        if not past:
            yield bytes((y,0,20)),band
            continue
        dirty=0
        for row in range(0,5120,640):
            if band[row:row+640]==past[row:row+640]:continue
            for col in range(20):
                if dirty & (1<<col):continue
                k=row+32*col
                if band[k:k+32]!=past[k:k+32]:dirty|=1<<col
            if dirty==0xfffff:break
        while dirty:
            x=(dirty&-dirty).bit_length()-1
            end=x+1
            while dirty & (1<<end):end+=1
            dirty &= ~((1<<end)-1)
            payload=band if end-x==20 else b''.join(band[r+x*32:r+end*32] for r in range(0,5120,640))
            yield bytes((y,x,end-x)),payload

def iv(direction,counter):
    return bytes([direction])+counter.to_bytes(11,"big")

class LinkStats:
    """One-second windows of authenticated display acknowledgements."""
    def __init__(self,client):
        self.ip=socket.inet_aton(client.getpeername()[0])
        self.start=self.since=time.monotonic()
        self.frames=self.elapsed=0
        self.sample=b''
        self.command=0
        self.has_light=False
        self.has_dim=False
        self.has_duty=False
        self.duty=None
        self.brightness=None
        self.light_command=0
        self.light=None
        self.printing=False
        self.draws=self.volume=0
        self.last_speed=0
        self.last_log=0

    def ack(self,sent,now,rssi=None,speed=0,size=0):
        self.volume+=size
        self.draws+=int(size>0)
        self.frames+=1
        self.elapsed+=now-sent
        span=now-self.since
        if span>=1:
            fps10=round(10*self.frames/span)
            ms=min(65535,round(1000*self.elapsed/self.frames))
            if not self.sample:
                signal=f", RSSI {rssi} dBm" if rssi else ""
                print(f"Display link: {fps10/10:.1f} fps, {ms} ms ACK{signal}",flush=True)
            self.sample=struct.pack('>4sIHH',self.ip,int(now-self.start),fps10,ms)
            if rssi is not None:self.sample+=struct.pack('b',rssi)
            if speed:
                self.sample+=struct.pack('>BHH',speed,round(10*self.draws/span),min(65535,round(self.volume/span/1024)))
                if speed!=self.last_speed or (self.draws>=4 and now-self.last_log>=10):
                    version="V1.4" if self.has_duty else "V1.3" if self.has_dim else "V1.2" if self.has_light else "V1.1"
                    print(f"KobraLink {version}: {speed} MHz, {fps10/10:.1f} fps, {self.draws/span:.1f} updates/s, {ms} ms per frame",flush=True)
                    self.last_speed=speed
                    self.last_log=now
                if self.has_light:self.sample+=bytes([self.light])
                if self.has_dim:self.sample+=bytes([self.brightness])
            self.draws=self.volume=0
            self.since=now
            self.frames=self.elapsed=0


def serve_tiles(client,aes,picture,control,stats,duration):
    """One frame in flight. Input packets wake the loop even when idle."""
    tx=rx=0
    counters=bytes(6)
    pending=False
    def seal(hdr,data):
        nonlocal tx
        out=hdr+aes.encrypt(iv(0,tx),data,hdr)
        tx+=1
        return out
    def receive():
        nonlocal rx,token,active_until,counters,pending
        packet=aes.decrypt(iv(1,rx),exact(client,27+stats.has_light+stats.has_dim+stats.has_duty),None)
        rx+=1
        rssi,speed,ack=struct.unpack('>bBB',packet[8:11])
        if speed not in (4,8,16,20,40) or ack>1:raise ValueError("Invalid display reply")
        level=packet[12] if stats.has_dim else None
        duty=packet[13] if stats.has_duty else None
        if stats.has_light and (stats.light!=packet[11] or stats.brightness!=level or stats.duty!=duty):
            minutes=packet[11]&127
            if minutes not in (0,1,2,5,10,15,30,60):raise ValueError("Invalid backlight timer")
            if stats.has_dim and level not in (0,5,10,15,20,30,50,75,255):raise ValueError("Invalid brightness")
            stats.light=packet[11]
            stats.brightness=level
            stats.duty=duty
            if stats.sample:stats.sample=stats.sample[:18]+packet[11:13]
            label=f"{minutes} min" if minutes else "Never"
            version="V1.4" if stats.has_duty else "V1.3" if stats.has_dim else "V1.2"
            idle=f"{level}%" if level and level!=255 else "off"
            setting=", PWM unavailable" if level==255 else f", idle {idle}" if stats.has_dim else ""
            output=idle if stats.light&128 else "on"
            if stats.has_duty:
                output="GPIO high" if duty==255 else "GPIO low" if duty==0 else f"PWM {duty}/255"
            print(f"KobraLink {version}: Backlight {output}, timer {label}{setting}",flush=True)
        now=time.monotonic()
        if ack:
            stats.ack(begin,now,rssi if -127<=rssi<0 else 0,speed,size)
        # A detent can arrive with the ACK itself or while sending the frame.
        # In either case paint the new selection before waiting for another input.
        if packet[:6]!=counters:
            counters=packet[:6]
            active_until=now+1.2
            pending=True
        token=control(packet[:8])
        return ack
    start=time.monotonic()
    active_until=start+1.2
    previous=b''
    token=control(bytes(8))
    time.sleep(.08)
    online=False
    while max(tx,rx)<0xffffff00 and (duration is None or time.monotonic()-start<duration):
        pending=False
        begin=time.monotonic()
        frame=picture()
        if len(frame)!=153600:raise ValueError('Invalid frame')
        parts=[]
        if stats.command:
            cmd=stats.command
            stats.command=0
            parts.append(seal(bytes((32,0,0)),bytes((cmd&127,cmd>>7))))
            previous=b''
        size=0
        for hdr,block in runs(frame,previous):
            parts.append(seal(hdr,block))
            size+=len(block)
        previous=frame
        parts.append(seal(bytes((30,0,0)),bytes((token,stats.light_command))))
        stats.light_command=0
        client.sendall(b''.join(parts))
        while not receive():
            if time.monotonic()-begin>5:raise TimeoutError('Missing frame ACK')
        if not online and duration is None:
            (Path(__file__).resolve().parent/'connected').write_text(str(os.getpid()))
            print('Display connected',flush=True)
            online=True
        if pending or stats.command or stats.light_command:continue
        period=.04 if time.monotonic()<active_until else (.2 if stats.printing else .5)
        if select.select([client],[],[],max(0,begin+period-time.monotonic()))[0]:
            if receive():raise ValueError('Unexpected frame ACK')
    client.sendall(seal(bytes((31,0,0)),bytes(2)))

def serve(client,key,picture,control,duration=None,stats=None):
    challenge=secrets.token_bytes(32)
    client.settimeout(5)
    client.sendall(challenge)
    mix=challenge+exact(client,32)
    proof=exact(client,32)
    # The authenticated prefix selects the reply length before the first frame.
    has_duty=hmac.compare_digest(proof,hmac.digest(key,b"\x07"+mix,"sha256"))
    has_dim=has_duty or hmac.compare_digest(proof,hmac.digest(key,b"\x06"+mix,"sha256"))
    has_light=has_dim or hmac.compare_digest(proof,hmac.digest(key,b"\x05"+mix,"sha256"))
    if has_light or hmac.compare_digest(proof,hmac.digest(key,b"\x04"+mix,"sha256")):
        aes=AESGCM(hmac.digest(key,b"\x02"+mix,"sha256"))
        stats=stats or LinkStats(client)
        stats.has_light=has_light
        stats.has_dim=has_dim
        stats.has_duty=has_duty
        return serve_tiles(client,aes,picture,control,stats,duration)
    has_rssi=hmac.compare_digest(proof,hmac.digest(key,b"\x03"+mix,"sha256"))
    if not has_rssi and not hmac.compare_digest(proof,hmac.digest(key,b"\x01"+mix,"sha256")):
        raise ValueError("Equipo no reconocido")
    aes=AESGCM(hmac.digest(key,b"\x02"+mix,"sha256"))
    tx=rx=0
    def send(idx,payload):
        nonlocal tx
        aad=bytes([idx])
        client.sendall(aad+aes.encrypt(iv(0,tx),payload,aad))
        tx+=1
    start=time.monotonic()
    previous=b""
    token=control(bytes(8))
    time.sleep(.1)
    bands=0
    signal=Path(__file__).resolve().parent/"connected"
    while tx<0xffffff00 and (duration is None or time.monotonic()-start<duration):
        begin=time.monotonic()
        frame=picture()
        if len(frame)!=153600:raise RuntimeError("Resolucion incorrecta")
        for i in range(30):
            sl=slice(i*5120,(i+1)*5120)
            if previous[sl]!=frame[sl]:
                send(i,frame[sl])
                bands+=1
        previous=frame
        if stats:sent=time.monotonic()
        send(30,bytes([token]))
        packet=aes.decrypt(iv(1,rx),exact(client,25 if has_rssi else 24),None)
        if stats:
            rssi=struct.unpack_from('b',packet,8)[0] if has_rssi else None
            if rssi is not None and not -127<=rssi<0:rssi=0
            stats.ack(sent,time.monotonic(),rssi)
        rx+=1
        token=control(packet[:8])
        if rx==1 and duration is None:
            signal.write_text(str(os.getpid()))
            print("Display connected",flush=True)
        time.sleep(max(.060,.115-(time.monotonic()-begin)))
    send(31,b"\0")
    print("END",rx,bands,flush=True)
