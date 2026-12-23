import { authenticated, boolean, date, entity, int, text, uuid } from '@microsoft/rayfin-core';

/**
 * A saved conversation in Ask, private to the person who had it: every action, reading included, is limited to rows
 * whose owner is the signed-in user. The id is the page's chat id (a UUID), so a chat keeps its id once saved.
 * `patients` is the JSON list of the patients in the conversation ({id, name}). The local app keeps the same
 * records in DuckDB (chat/history.py).
 */
@entity()
@authenticated('*', {
  policy: (claims, item) => claims.sub.eq(item.owner),
})
export class AskChat {
  @uuid() id!: string;
  @text({ max: 128 }) owner!: string;
  @uuid({ optional: true }) folderId?: string;
  @text({ min: 1, max: 200 }) title!: string;
  @text({ max: 8 }) origin!: string;
  @boolean() archived!: boolean;
  @date({ optional: true }) archivedAt?: Date;
  @text({ max: 200, optional: true }) sessionId?: string;
  @text({ max: 100, optional: true }) model?: string;
  @int({ min: 0 }) turns!: number;
  @text({ optional: true }) patients?: string;
  @date() createdAt!: Date;
  @date() updatedAt!: Date;
}
