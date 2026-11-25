#pragma once
const int N_FEATURES = 10;
const char* FEATURE_NAMES[] = {"mq2", "mq3", "mq4", "mq5", "mq135", "mq136", "mq137", "mq138", "temperature", "humidity"};

const float SCALER_MEAN[] = {
  566.902705f, 373.153049f, 29.179140f, 1482.518882f,
  143.013595f, 207.953104f, 595.629291f, 56.481530f,
  31.799863f, 74.931530f,
};

const float SCALER_SCALE[] = {
  114.839066f, 137.223578f, 22.386400f, 196.667841f,
  114.297165f, 85.210671f, 116.572415f, 38.411465f,
  0.666187f, 8.494611f,
};
