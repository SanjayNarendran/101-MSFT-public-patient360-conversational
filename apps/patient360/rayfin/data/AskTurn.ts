import { authenticated, date, decimal, entity, int, text, uuid } from '@microsoft/rayfin-core';

/**
 * One answered question of a saved Ask conversation, private to its owner. `events` is the answer's event stream as
 * JSON (its steps, tool calls and text), which the page draws again, cards included, when the chat is reopened.
 */
@entity()
@authenticated('*', {
  policy: (claims, item) => claims.sub.eq(item.owner),
})
export class AskTurn {
  @uuid() id!: string;
  @text({ max: 128 }) owner!: string;
  @uuid() chatId!: string;
  @int({ min: 0 }) idx!: number;
  @text({ min: 1, max: 4000 }) question!: string;
  @text({ optional: true }) context?: string;
  @text({ max: 300, optional: true }) about?: string;
  @text({ max: 600, optional: true }) preview?: string;
  @text({ max: 16 }) status!: string;
  @decimal({ precision: 9, scale: 1 }) secs!: number;
  @text() events!: string;
  @date() createdAt!: Date;
}
