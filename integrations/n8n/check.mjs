// Run with Node 22+ after publishing connection-check.json in n8n.
import { randomUUID } from 'node:crypto';

const endpoint = new URL(process.env.DEVPILOT_N8N_WEBHOOK_URL);
const token = process.env.DEVPILOT_N8N_WEBHOOK_TOKEN;
if (endpoint.protocol !== 'https:' || !token) {
  throw new Error('Configure an HTTPS webhook URL and a webhook token.');
}
const requestId = randomUUID();
const response = await fetch(endpoint, {
  method: 'POST',
  redirect: 'error',
  signal: AbortSignal.timeout(15000),
  headers: { 'Content-Type': 'application/json', 'X-DevPilot-Token': token },
  body: JSON.stringify({ requestId }),
});
if (response.status !== 200 || (await response.json()).requestId !== requestId) {
  throw new Error('n8n connection check failed (HTTP ' + response.status + ').');
}
console.log('n8n confirmed request ' + requestId);
