type ChannelAccountState = { status: string; connected_at: string };

export function channelStatusSummary(
  accounts: ChannelAccountState[],
  now = Date.now(),
): string {
  const connected = accounts.filter((account) => account.status === "connected").length;
  const reconnect = accounts.filter((account) => account.status === "reauth_required").length;
  const pending = accounts.filter((account) => account.status === "pending_selection").length;
  const connecting = accounts.filter((account) => account.status === "connecting");
  const stalled = connecting.filter((account) => now - Date.parse(account.connected_at) >= 120_000).length;
  const inProgress = connecting.length - stalled;
  const labels: string[] = [];

  if (connected) labels.push(`${connected} connected`);
  if (reconnect) labels.push(`${reconnect} reconnect required`);
  if (pending) labels.push(`${pending} ${pending === 1 ? "Page" : "Pages"} to choose`);
  if (stalled) labels.push(`${stalled} ${stalled === 1 ? "connection" : "connections"} to resume`);
  if (inProgress) labels.push(`${inProgress} connecting`);

  return labels.join(" · ") || "Not connected";
}
