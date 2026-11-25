#pragma once
// Genere par 02_Code_Source/ia/train_models.py - StandardScaler (toutes les donnees)
// Normalisation : x_norm = (x - SCALER_MEAN[i]) / SCALER_SCALE[i]
const int N_FEATURES = 10;
const char* FEATURE_NAMES[] = {"mq2", "mq3", "mq4", "mq5", "mq135", "mq136", "mq137", "mq138", "temperature", "humidity"};

const float SCALER_MEAN[] = {
  572.194694f, 414.574134f, 41.063440f, 1536.925217f,
  202.602441f, 260.024607f, 631.890421f, 79.774547f,
  31.664060f, 76.562585f,
};

const float SCALER_SCALE[] = {
  103.795227f, 143.454508f, 28.834630f, 215.056055f,
  137.689063f, 115.515693f, 127.408357f, 52.630988f,
  0.652364f, 8.214350f,
};
