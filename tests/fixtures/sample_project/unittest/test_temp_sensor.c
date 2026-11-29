/**
 * @file test_temp_sensor.c
 * @brief temp_sensor の単体テストです（テスト用のサンプルです）。
 *
 * テストのコードには、製品のコード（@satisfies）とは別の名前のタグ（@verifies）を使っています。
 * 設定ファイルの [code] の tags に、名前を 2 つ並べて書けることを確かめるためです。
 */
#include "temp_sensor.h"

/**
 * @brief 温度の生値を読めることを確かめます。
 * @verifies SWR_001
 */
void test_temp_sensor_read_raw(void)
{
    (void)temp_sensor_read_raw();
}
