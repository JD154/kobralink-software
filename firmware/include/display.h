#pragma once
#include <Arduino.h>
#include <driver/spi_master.h>
#include <Preferences.h>

#include KOBRALINK_PROFILE
static_assert(kWidth==320 && kHeight==240,"The V1.4 wire protocol requires 320x240");
static spi_device_handle_t lcdBus=nullptr;
static uint8_t speedMHz=4;
static uint8_t savedMHz=16;
static Preferences settings;
static bool validMHz(uint8_t mhz){
  return mhz==4 || mhz==8 || mhz==16 || mhz==20 || mhz==40;
}
static void setSpeed(uint8_t mhz){
  if(!validMHz(mhz) || (lcdBus && speedMHz==mhz))return;
  if(lcdBus)ESP_ERROR_CHECK(spi_bus_remove_device(lcdBus));
  spi_device_interface_config_t dev={};
  dev.clock_speed_hz=int(mhz)*1000000;
  dev.spics_io_num=-1;
  dev.queue_size=1;
  dev.flags=SPI_DEVICE_HALFDUPLEX;
  ESP_ERROR_CHECK(spi_bus_add_device(SPI2_HOST,&dev,&lcdBus));
  speedMHz=mhz;
}
static void startBus(){
  spi_bus_config_t bus={};
  bus.mosi_io_num=kData;
  bus.miso_io_num=-1;
  bus.sclk_io_num=kClk;
  bus.quadwp_io_num=bus.quadhd_io_num=-1;
  bus.max_transfer_sz=5120;
  ESP_ERROR_CHECK(spi_bus_initialize(SPI2_HOST,&bus,SPI_DMA_CH_AUTO));
  setSpeed(4);
  if(settings.begin("kobralink",false)){
    uint8_t saved=settings.getUChar("mhz",16);
    if(validMHz(saved))savedMHz=saved;
  }
  // Physical recovery works even if a previous clock setting was unreadable.
  if(digitalRead(kButton)==LOW){
    savedMHz=4;
    settings.putUChar("mhz",4);
  }
}
static void writeLCD(const uint8_t *data,size_t size){
  spi_transaction_t t={};
  t.length=size*8;
  if(size<=4){
    t.flags=SPI_TRANS_USE_TXDATA;
    for(size_t i=0;i<size;i++)t.tx_data[i]=data[i];
    ESP_ERROR_CHECK(spi_device_polling_transmit(lcdBus,&t));
  }else{
    t.tx_buffer=data;
    ESP_ERROR_CHECK(spi_device_transmit(lcdBus,&t));
  }
}
static inline void writeLCDByte(uint8_t value){writeLCD(&value,1);}


static void selectPanel() {
  digitalWrite(kCs, LOW);
}
static void releasePanel() {
  digitalWrite(kCs, HIGH);
}
static void sendCommand(uint8_t cmd) {
  digitalWrite(kDc, LOW);
  writeLCDByte(cmd);
  digitalWrite(kDc, HIGH);
}
static void commandOnly(uint8_t cmd) {
  selectPanel();
  sendCommand(cmd);
  releasePanel();
}
static portMUX_TYPE guard=portMUX_INITIALIZER_UNLOCKED;

static volatile int phase=0, restPhase=0, partialEdges=0, steps=0;
static volatile unsigned invalid=0;
static int ARDUINO_ISR_ATTR readPhase() {
  return (digitalRead(kEncA)<<1) | digitalRead(kEncB);
}
static void ARDUINO_ISR_ATTR edgeISR() {
  portENTER_CRITICAL_ISR(&guard);
  const int prev=phase, next=readPhase(), delta=prev^next;
  if (delta==3) {
    ++invalid;
    partialEdges=0;
  }
  else if (delta) {
    // Horario en esta unidad con A1 y A6 sin intercambiar: 11, 01, 00, 10, 11.
    partialEdges+=((prev>>1)^(next&1)) ? -1 : 1;
    // Al volver al reposo se descartan los rebotes y los recorridos incompletos.
    if(next==restPhase){
      if(partialEdges==kEdgesPerStep && steps<99999) ++steps;
      else if(partialEdges==-kEdgesPerStep && steps>-99999) --steps;
      partialEdges=0;
    }
  }
  phase=next;
  portEXIT_CRITICAL_ISR(&guard);
}

constexpr uint16_t bg=0x0864, card=0x1127, ink=0xffff, muted=0x963a,
                   mint=0x4f57, amber=0xfdaa, dark=0x0042;
static const char alphabet[]="0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ+-<>.";
static const uint8_t glyphs[][5]={
 {62,81,73,69,62},{0,66,127,64,0},{66,97,81,73,70},{33,65,69,75,49},{24,20,18,127,16},
 {39,69,69,69,57},{60,74,73,73,48},{1,113,9,5,3},{54,73,73,73,54},{6,73,73,41,30},
 {126,17,17,17,126},{127,73,73,73,54},{62,65,65,65,34},{127,65,65,34,28},{127,73,73,73,65},
 {127,9,9,9,1},{62,65,73,73,122},{127,8,8,8,127},{0,65,127,65,0},{32,64,65,63,1},
 {127,8,20,34,65},{127,64,64,64,64},{127,2,12,2,127},{127,4,8,16,127},{62,65,65,65,62},
 {127,9,9,9,6},{62,65,81,33,94},{127,9,25,41,70},{70,73,73,73,49},{1,1,127,1,1},
 {63,64,64,64,63},{31,32,64,32,31},{63,64,56,64,63},{99,20,8,20,99},{7,8,112,8,7},
 {97,81,73,69,67},{8,8,62,8,8},{8,8,8,8,8},{8,20,34,65,0},{0,65,34,20,8},{0,96,96,0,0}
};
static_assert(sizeof(alphabet)-1 == sizeof(glyphs)/5, "Fuente incompleta");
static void axis(uint8_t cmd,int first,int last){
  sendCommand(cmd);
  const uint8_t bounds[]={uint8_t(first>>8),uint8_t(first),uint8_t(last>>8),uint8_t(last)};
  writeLCD(bounds,4);
}
// Renderiza una ventana a la vez, con una sola fila RGB565 en RAM.
static void tile(int x,int y,int w,int h,uint16_t base,const char* str="",int scale=1,uint16_t fg=ink){
  static uint8_t line[640];
  int ids[24],n=0;
  while(str[n] && n<24){
    int j=0; while(alphabet[j] && alphabet[j]!=str[n])++j;
    ids[n++]=alphabet[j]?j:-1;
  }
  int dx=(w-(6*n-1)*scale)/2,dy=(h-7*scale)/2;
  selectPanel(); axis(0x2a,x,x+w-1); axis(0x2b,y,y+h-1); sendCommand(0x2c);
  int last=-2;
  for(int r=0;r<h;++r){
    int bit=r>=dy && r<dy+7*scale ? (r-dy)/scale : -1;
    if(bit!=last){
      for(int i=0;i<w;++i){
        uint16_t col=base;
        if(bit>=0 && i>=dx){
          int p=(i-dx)/scale, idx=p/6, k=p%6;
          if(idx<n && ids[idx]>=0 && k<5 && (glyphs[ids[idx]][k]&(1<<bit)))col=fg;
        }
        line[2*i]=col>>8; line[2*i+1]=col&255;
      }
      last=bit;
    }
    writeLCD(line,w*2);
  }
  releasePanel();
}
static void initLCD() {
  pinMode(kCs, OUTPUT);
  digitalWrite(kCs, HIGH);
  pinMode(kDc, OUTPUT);
  pinMode(kAux, OUTPUT);
  startBus();
  digitalWrite(kAux, HIGH);
  delay(160);
  commandOnly(0x01);
  delay(150);
  commandOnly(0x11);
  delay(120);
  selectPanel();
  sendCommand(0x36);
  writeLCDByte(kOrientation);
  for (const auto &entry : initTable) {
    sendCommand(entry[0]);
    for (int i=0; i<entry[1]; ++i) writeLCDByte(entry[i+2]);
  }
  releasePanel();
  commandOnly(0x20);
  tile(0,0,320,240,bg);
  commandOnly(0x29);

}
