/**
 * @file old_protocol.c
 * @brief 古い送信方式です（テスト用のサンプルです）。
 *
 * タグの書き間違いを見つけられるかを確かめるため、下のほうに、わざと間違えたタグも書いています。
 */

/**
 * @brief 古い方式で温度を送ります。
 * @satisfies SWR_004
 */
void old_protocol_send(void)
{
}

/* ここから下は、わざと間違えたタグです（needs.json にない ID、ID の形でない書き方、ID がないもの）。 */
/** @satisfies SWR_999 */
/** @satisfies swr_003 */
/** @satisfies */
