/**
 * @file can_frame.c
 * @brief 温度を CAN フレームに詰めます（テスト用のサンプルです）。
 *
 * 1 つのタグに、「,」で区切って 2 つの ID を書く形を確かめるためのファイルです。
 */
#include <stdint.h>

#include "temp_sensor.h"

/**
 * @brief 温度を読み、CAN フレームのデータに詰めます。
 * @satisfies SWR_001, SWR_003
 */
void can_frame_pack_temperature(uint8_t data[8])
{
    int32_t raw = temp_sensor_read_raw();
    data[0] = (uint8_t)(raw & 0xFF);
    data[1] = (uint8_t)((raw >> 8) & 0xFF);
}
