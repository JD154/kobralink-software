#include <WiFi.h>
#include "display.h"
#include "transport.h"

void setup(){
  Serial.begin(115200);
  pinMode(kEncA,INPUT_PULLUP);
  pinMode(kEncB,INPUT_PULLUP);
  pinMode(kButton,INPUT_PULLUP);
  initLCD();
  startLight();
  const uint8_t savedLight=settings.getUChar("light",5);
  if(validMinutes(savedLight))lightMinutes=savedLight;
  wakeLight(millis());
  restPhase=readPhase();
  phase=restPhase;
  attachInterrupt(digitalPinToInterrupt(kEncA),edgeISR,CHANGE);
  attachInterrupt(digitalPinToInterrupt(kEncB),edgeISR,CHANGE);
  WiFi.persistent(false);
  message("STARTING DISPLAY");
}

void loop(){
  runPanel();
}
