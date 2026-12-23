import { authenticated, date, entity, text, uuid } from '@microsoft/rayfin-core';

/**
 * A folder of saved Ask conversations, private to its owner. Folders nest (`parentId`); the one folder of kind
 * 'quick' collects the chats started in the record's side panel.
 */
@entity()
@authenticated('*', {
  policy: (claims, item) => claims.sub.eq(item.owner),
})
export class AskFolder {
  @uuid() id!: string;
  @text({ max: 128 }) owner!: string;
  @uuid({ optional: true }) parentId?: string;
  @text({ min: 1, max: 120 }) name!: string;
  @text({ max: 8 }) kind!: string;
  @date() createdAt!: Date;
  @date() updatedAt!: Date;
}
