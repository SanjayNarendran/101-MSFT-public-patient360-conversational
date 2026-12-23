/**
 * Revenue cycle Rayfin Functions: issues HMAC-signed short-lived tickets for the shared Copilot relay in Azure
 * Container Apps (the revenue cycle app's routes live under /rcm). The relay serves nobody without a valid ticket and runs
 * each user's Copilot sessions on their own GitHub sign-in.
 */
import { createHmac } from 'node:crypto';

import { UserDataFunctions, type RayfinContext } from '@microsoft/fabric-user-data-functions';

import { CONFIG } from './config.generated.js';

type Schema = Record<string, never>;

export type ChatTicket = { ticket: string; expiresAt: number; chatUrl: string; user: string };

function claims(accessToken: string): Record<string, unknown> {
  try {
    return JSON.parse(Buffer.from(accessToken.split('.')[1], 'base64url').toString('utf8'));
  } catch {
    return {};
  }
}

function callerOid(payload: Record<string, unknown>): string {
  return String(payload.oid ?? payload.sub ?? '').split('/').filter(Boolean).pop() ?? '';
}

const udf = new UserDataFunctions();

udf.func(
  'chatTicket',
  async (ctx: RayfinContext<Schema>): Promise<ChatTicket> => {
    const payload = claims(ctx.accessToken);
    const oid = callerOid(payload);
    if (!/^[0-9a-f-]{36}$/i.test(oid)) throw new Error('Could not determine who is signed in; sign in again.');
    if (!CONFIG.chatUrl) throw new Error('The Copilot relay URL is not configured.');
    const user = ['upn', 'email', 'preferred_username']
      .map((k) => payload[k])
      .find((v) => typeof v === 'string' && v.includes('@')) as string | undefined;
    const expiresAt = Math.floor(Date.now() / 1000) + 30 * 60;
    const body = Buffer.from(JSON.stringify({ oid, upn: user ?? `Entra user ${oid}`, exp: expiresAt })).toString('base64url');
    const signature = createHmac('sha256', ctx.Secrets.CHAT_TICKET_KEY).update(body).digest('base64url');
    return { ticket: `${body}.${signature}`, expiresAt, chatUrl: CONFIG.chatUrl, user: user ?? '' };
  },
  []
);
