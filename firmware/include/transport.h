#pragma once
#include <mbedtls/gcm.h>
#include <mbedtls/md.h>
#include <esp_ota_ops.h>
#include <esp_random.h>

// Firmware releases only. Next release V1.5.
#define KOBRA_VERSION "V1.4"

// Configuración en el último sector de app0. No usa USB para arrancar.
static uint8_t cfg[137],packet[5136];
DMA_ATTR static uint8_t pixels[5120];
static WiFiClient linkKS;
static mbedtls_gcm_context aes;
static uint8_t clicksKS, backsKS, seenKS, downKS, targetKS;
static uint32_t startedKS;
static int downStepKS;
static bool validPress;
static bool sampleKS=false, pressedKS=false;
static uint32_t buttonTimeKS;
static int initialKS, lastStepKS, physicalKS;
static uint32_t activityKS, wakeTurnStartKS;
static uint8_t lightMinutes=5;
static bool idleLight, previewLight, wakePressKS, wakeTurnKS;
static uint8_t idlePercent=20;
static constexpr uint8_t lightChannel=0;
static bool pwmReady, pwmAttached;

static bool validBrightness(uint8_t n){
  return n==0 || n==5 || n==10 || n==15 || n==20 || n==30 || n==50 || n==75;
}
static void startLight(){
  const uint8_t saved=settings.getUChar("idlePct",20);
  if(validBrightness(saved))idlePercent=saved;
  pwmReady=ledcSetup(lightChannel,2000,8)!=0;
  // Leave GPIO16 driven HIGH by initLCD throughout boot and normal use.
  if(!pwmReady)idlePercent=0;
}
static void setLight(uint8_t percent){
  if(percent>0 && percent<100 && pwmReady){
    // Attach first. The S2 latches duty on a PWM period boundary.
    if(!pwmAttached){
      ledcAttachPin(kAux,lightChannel);
      pwmAttached=true;
    }
    const uint32_t duty=(255u*percent+50)/100;
    ledcWrite(lightChannel,duty);
    delay(2);
    if(ledcRead(lightChannel)==duty)return;
    // Retry on the next idle period. Never leave a failed preview black.
    Serial.println("BACKLIGHT PWM ERROR");
  }
  if(pwmAttached){
    ledcDetachPin(kAux);
    pinMode(kAux,OUTPUT);
    pwmAttached=false;
  }
  digitalWrite(kAux,percent?HIGH:LOW);
}

static bool validMinutes(uint8_t n){
  return n==0 || n==1 || n==2 || n==5 || n==10 || n==15 || n==30 || n==60;
}
static void wakeLight(uint32_t now){
  activityKS=now;
  if(idleLight || previewLight){
    setLight(100);
    idleLight=previewLight=false;
  }
}
// Frame command: 0 unchanged, 64 wake, 65 + percent/5 brightness,
// 0x80 | minutes save timer (0 = never).
static void lightControl(uint8_t cmd){
  if(cmd==0x40){wakeLight(millis());return;}
  if(pwmReady && cmd>=65 && cmd<=80){
    const uint8_t level=(cmd-65)*5;
    if(!validBrightness(level))return;
    wakeLight(millis());
    if(level!=idlePercent && settings.putUChar("idlePct",level)!=1)return;
    idlePercent=level;
    // Never black out the menu to preview Off.
    if(level){
      setLight(level);
      previewLight=true;
    }
    return;
  }
  const uint8_t minutes=cmd&0x7f;
  if(!(cmd&0x80) || !validMinutes(minutes))return;
  wakeLight(millis());
  if(minutes!=lightMinutes && settings.putUChar("light",minutes)==1)lightMinutes=minutes;
}

static void message(const char *s){
  tile(0,0,320,240,bg);
  tile(0,43,320,36,bg,"KOBRALINK " KOBRA_VERSION,3,ink);
  tile(0,88,320,25,bg,"KLIPPERSCREEN DISPLAY",2,mint);
  tile(12,140,296,48,card,s,2,ink);
  Serial.printf("KobraAuto " KOBRA_VERSION " %s\n",s);
}
static void sampleButton(){
  bool down=digitalRead(kButton)==LOW;
  uint32_t now=millis();
  const int current=steps;
  if(previewLight && now-activityKS>=2000){
    setLight(100);
    previewLight=false;
  }
  // Keep the logical counter still across the wake gesture, including a held
  // press or a quick burst of detents. The ISR owns the physical counter.
  if(wakeTurnKS && now-wakeTurnStartKS>=180)wakeTurnKS=false;
  if(down || pressedKS || current!=physicalKS){
    if(idleLight){
      wakePressKS=down;
      wakeTurnKS=!down;
      wakeTurnStartKS=now;
      validPress=false;
    }
    if(wakePressKS || wakeTurnKS)initialKS+=current-physicalKS;
    physicalKS=current;
    wakeLight(now);
  }else if(!idleLight && lightMinutes && now-activityKS>=60000UL*lightMinutes){
    setLight(idlePercent);
    idleLight=true;
  }
  if(down!=sampleKS){
    sampleKS=down;buttonTimeKS=now;
    if(down && !pressedKS){downKS=seenKS;downStepKS=current;}
  }
  if(pressedKS && current!=downStepKS)validPress=false;
  if(pressedKS!=sampleKS && now-buttonTimeKS>=25){
    pressedKS=sampleKS;
    if(pressedKS){
      startedKS=buttonTimeKS;
      validPress=!wakePressKS && downKS!=0 && downStepKS==current;
    } else if(validPress){
      targetKS=downKS;
      if(buttonTimeKS-startedKS>=750) ++backsKS;
      else ++clicksKS;
      validPress=false;
    }
  }
  if(!down && !pressedKS && now-buttonTimeKS>=25)wakePressKS=false;
}
static void pollUSB(){
  sampleButton();
  if(Serial.available() && Serial.read()=='?')Serial.println("KobraAuto " KOBRA_VERSION " USB");
}
static uint32_t txKS, sampleTimeKS, lastEventKS;
static uint8_t lastShortKS, lastLongKS;
static int8_t rssiKS;
static bool sessionKS;
static void makeIV(uint8_t*,uint8_t,uint32_t);
static bool reportKS(bool ack){
  const int current=physicalKS-initialKS;
  const uint32_t now=millis();
  if(!ack && ((current==lastStepKS && lastShortKS==clicksKS && lastLongKS==backsKS) ||
              now-lastEventKS<6))return true;
  if(txKS>=0xffffff00u)return false;
  if(txKS==0 || now-sampleTimeKS>=1000){
    sampleTimeKS=now;
    int32_t dbm=WiFi.status()==WL_CONNECTED ? WiFi.RSSI() : 0;
    rssiKS=(dbm>=-127 && dbm<0) ? int8_t(dbm) : 0;
  }
  const uint32_t pos=uint32_t(current);
  uint8_t values[]={uint8_t(pos>>24),uint8_t(pos>>16),uint8_t(pos>>8),uint8_t(pos),
                    clicksKS,backsKS,targetKS,uint8_t(invalid),uint8_t(rssiKS),speedMHz,uint8_t(ack),
                    uint8_t(lightMinutes | (idleLight?0x80:0)),
                    uint8_t(pwmReady ? idlePercent : 255),
                    uint8_t(pwmAttached ? ledcRead(lightChannel) : (idleLight && !idlePercent ? 0 : 255))};
  uint8_t iv[12],reply[sizeof(values)+16];
  makeIV(iv,1,txKS++);
  if(mbedtls_gcm_crypt_and_tag(&aes,MBEDTLS_GCM_ENCRYPT,sizeof(values),iv,12,nullptr,0,values,reply,16,reply+sizeof(values))
     || linkKS.write(reply,sizeof(reply))!=sizeof(reply))return false;
  lastStepKS=current;
  lastShortKS=clicksKS;
  lastLongKS=backsKS;
  lastEventKS=now;
  return true;
}
static bool receiveKS(uint8_t* p,int count){
  uint32_t start=millis();
  while(count>0){
    pollUSB();
    if(sessionKS && !reportKS(false))return false;
    if(millis()-start>8000)return false;
    if(!linkKS.available()){
      if(!linkKS.connected())return false;
      delay(1);
      continue;
    }
    int n=linkKS.read(p,count);
    if(n<=0)return false;
    p+=n;
    count-=n;
  }
  return true;
}
static void makeIV(uint8_t *iv,uint8_t side,uint32_t n){
  iv[0]=side;
  for(int i=1;i<8;i++)iv[i]=0;
  for(int i=0;i<4;i++)iv[11-i]=uint8_t(n>>(i*8));
}
static void drawRun(int band,int start,int blocks){
  selectPanel();
  axis(0x2a,start*16,(start+blocks)*16-1);
  axis(0x2b,8*band,8*band+7);
  sendCommand(0x2c);
  writeLCD(pixels,blocks*256);
  releasePanel();
  sampleButton();
}
static const char* viewKS(){
  // IP, puerto big endian, secreto compartido, SSID[33], clave WiFi[65].
  cfg[70]=cfg[135]=0;
  if(WiFi.status()!=WL_CONNECTED){
    message("CONNECTING TO WI-FI");
    WiFi.mode(WIFI_STA);
    WiFi.setSleep(false);
    WiFi.begin((char*)cfg+38,(char*)cfg+71);
  }
  uint32_t start=millis();
  while(WiFi.status()!=WL_CONNECTED){
    if(millis()-start>22000)return "WI-FI TIMEOUT";
    pollUSB();delay(50);
  }
  message("CONNECTING TO SERVER");
  IPAddress host(cfg[0],cfg[1],cfg[2],cfg[3]);
  if(!linkKS.connect(host,(cfg[4]<<8)|cfg[5],5000))return "SERVER UNREACHABLE";
  linkKS.setNoDelay(true);
  uint8_t mix[65],proof[32],iv[12];
  if(!receiveKS(mix+1,32))return "NO SERVER RESPONSE";
  esp_fill_random(mix+33,32);
  mix[0]=7; // V1.4 uses direct GPIO at full brightness, PWM only when dimmed.
  const auto* hash=mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
  if(!hash || mbedtls_md_hmac(hash,cfg+6,32,mix,sizeof(mix),proof)
      || linkKS.write(mix+33,32)!=32 || linkKS.write(proof,32)!=32)return "SESSION ERROR";
  mix[0]=2;
  if(mbedtls_md_hmac(hash,cfg+6,32,mix,sizeof(mix),proof)
      || mbedtls_gcm_setkey(&aes,MBEDTLS_CIPHER_ID_AES,proof,256))return "SESSION ERROR";
  for(volatile uint8_t &v:proof)v=0;
  uint32_t rx=0;
  txKS=0;
  initialKS=physicalKS=steps;
  lastStepKS=0;
  wakePressKS=wakeTurnKS=false;
  wakeLight(millis());
  clicksKS=backsKS=seenKS=downKS=targetKS=lastShortKS=lastLongKS=0;
  validPress=false;
  sampleKS=pressedKS=digitalRead(kButton)==LOW;
  sessionKS=true;
  setSpeed(savedMHz);
  while(rx<0xffffff00u){
    uint8_t hdr[3];
    if(!receiveKS(hdr,3))return "SESSION CLOSED";
    const int band=hdr[0], x=hdr[1], blocks=hdr[2];
    if(band>32 || (band<30 ? (!blocks || x+blocks>20) : (x || blocks)))return "INVALID BLOCK";
    const int n=band<30?blocks*256:2;
    if(!receiveKS(packet,n+16))return "LINK LOST";
    makeIV(iv,0,rx++);
    if(mbedtls_gcm_auth_decrypt(&aes,n,iv,12,hdr,3,packet+n,16,packet,pixels))return "DATA ERROR";
    if(band==31)return "SESSION ENDED";
    if(band==32){
      if(!validMHz(pixels[0]))return "INVALID SPEED";
      setSpeed(pixels[0]);
      if(pixels[1]==1 && speedMHz!=savedMHz && settings.putUChar("mhz",speedMHz)==1)savedMHz=speedMHz;
      continue;
    }
    if(band<30){drawRun(band,x,blocks);continue;}
    seenKS=pixels[0];
    sampleButton();
    lightControl(pixels[1]);
    if(!reportKS(true))return "SEND ERROR";
    if(txKS==1)Serial.println("KobraAuto " KOBRA_VERSION " FIRST FRAME RECEIVED");
  }
  return "SESSION ENDED";
}
static bool loadConfig(){
  const auto* part=esp_ota_get_running_partition();
  uint8_t header[8],mac[32],expected[32];
  if(!part||part->address!=0x10000||part->size!=0x140000)return false;
  if(esp_partition_read(part,0x13f000,header,8)!=ESP_OK ||
     esp_partition_read(part,0x13f008,cfg,136)!=ESP_OK ||
     esp_partition_read(part,0x13f090,expected,32)!=ESP_OK)return false;
  for(int i=0;i<8;i++)if(header[i]!="KOBRA05!"[i])return false;
  if(mbedtls_md_hmac(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256),cfg+6,32,cfg,136,mac))return false;
  for(int i=0;i<32;i++)if(mac[i]!=expected[i])return false;
  return cfg[38]!=0 && cfg[71]!=0;
}
static void runPanel(){
  if(!loadConfig()){
    message("CONFIG MISSING");
  }else{
    mbedtls_gcm_init(&aes);
    const char* result=viewKS();
    if(sessionKS)wakeLight(millis());
    sessionKS=false;
    setSpeed(4);
    linkKS.stop();
    mbedtls_gcm_free(&aes);
    message(result);
  }
  for(volatile uint8_t &v:cfg)v=0;
  for(int i=0;i<60;i++){pollUSB();delay(50);}
}
