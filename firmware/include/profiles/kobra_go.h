#pragma once
#include <stdint.h>

#if !defined(CONFIG_IDF_TARGET_ESP32S2)
#error Selecciona LOLIN S2 Mini (ESP32-S2).
#endif

constexpr int kClk = 7;    // A9
constexpr int kData = 11;  // A8
constexpr int kCs = 12;    // A7
constexpr int kDc = 5;     // A3
constexpr int kAux = 16;   // A4 -> R44 -> Q11. Retroiluminación activa en alto.
constexpr int kWidth = 320, kHeight = 240;
constexpr int kEncA=35, kButton=33, kEncB=18;  // A1, A2, A6
constexpr int kEdgesPerStep=4;
constexpr uint8_t kOrientation=0xB0;

// Parámetros del perfil de Anycubic Kobra Go, source/board/bsp_spi_tft.cpp
// (LCD_Init). Cada fila contiene comando, longitud y datos.
static const uint8_t initTable[][16] = {
  {0x3A,1,0x05}, {0xB2,5,5,5,0,0x33,0x33}, {0xB7,1,0x35},
  {0xBB,1,0x28}, {0xC0,1,0x2C}, {0xC2,1,1}, {0xC3,1,0x0B},
  {0xC4,1,0x20}, {0xC6,1,0x0F}, {0xD0,2,0xA4,0xA1},
  {0xE0,14,0xD0,1,8,15,17,0x2A,0x36,0x55,0x44,0x3A,11,6,17,0x20},
  {0xE1,14,0xD0,2,7,10,11,0x18,0x34,0x43,0x4A,0x2B,0x1B,0x1C,0x22,0x1F}
};
