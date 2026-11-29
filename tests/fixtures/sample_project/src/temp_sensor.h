/**
 * @file temp_sensor.h
 * @brief 温度センサーを読む関数の宣言です（テスト用のサンプルです）。
 *
 * sphinx-needs-mcp のテストで、コードのタグ（@satisfies）を読めるかを確かめるために置いています。
 */
#ifndef TEMP_SENSOR_H
#define TEMP_SENSOR_H

#include <stdint.h>

/**
 * @brief 温度センサーから、温度の生値を読みます。
 * @satisfies SWR_001
 */
int32_t temp_sensor_read_raw(void);

#endif /* TEMP_SENSOR_H */
