// Copy this file to include/config.h and fill in your values (config.h is git-ignored).
#pragma once

// Wi-Fi the node joins. The laptop running the backend must be on the same network.
#define WIFI_SSID "your-wifi"
#define WIFI_PASSWORD "your-password"

// Address of the laptop running the backend (find it with `ipconfig getifaddr en0` on macOS).
#define SERVER_HOST "192.168.1.20"
#define SERVER_PORT 8000

// Must match the device the dashboard expects. "node-01" is pre-registered in the Borshchiv peatland zone.
#define DEVICE_ID "node-01"
#define DEVICE_NAME "Node 01"

// How often to send a reading.
#define SEND_INTERVAL_MS 30000UL

// HW-038 calibration: A0 value with the probe dry (in air) and fully in water.
// Measure both once with the Serial Monitor and put the numbers here.
#define WATER_RAW_DRY 20
#define WATER_RAW_WET 700
