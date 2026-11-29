/**
 * @file temp_sensor.c
 * @brief 温度センサーを読む関数の定義です（テスト用のサンプルです）。
 *
 * 中かっこで囲む書き方（@satisfies{ID}）を読めるかを確かめるため、ここではその形で書いています。
 */
#include "temp_sensor.h"

/**
 * @brief 温度センサーから、温度の生値を読みます。
 * @satisfies{SWR_001}
 */
int32_t temp_sensor_read_raw(void)
{
    return 0x1234;
}
