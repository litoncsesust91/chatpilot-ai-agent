export function shouldMarkConversationRead(
  unreadCount: number,
  isVisible: boolean,
  isFocused: boolean,
): boolean {
  return unreadCount > 0 && isVisible && isFocused;
}

export function inboxRefreshDelay(isVisible: boolean, isFocused: boolean): number | null {
  if (!isVisible) return null;
  return isFocused ? 5_000 : 15_000;
}

export function deliveryNotice(
  status: string,
  sentMessage: string,
  queuedMessage: string,
  failedMessage: string,
): string {
  if (status === "sent") return sentMessage;
  if (status === "queued") return queuedMessage;
  if (status === "failed") return failedMessage;
  return "Delivery status is unavailable. Refresh the conversation before acting.";
}

export function deliveryErrorText(code: string): string {
  const messages: Record<string, string> = {
    whatsapp_delivery_failed:
      "WhatsApp reported this reply was not delivered. Check the recipient and reply window before sending another reply.",
    delivery_unknown:
      "ChatPilot could not confirm whether the channel accepted this reply. Check the channel conversation before sending it again.",
    meta_connect_failed:
      "ChatPilot could not connect to Meta. You can retry this reply safely.",
    meta_rate_limited:
      "Meta is temporarily rate limiting replies. Wait a moment, then retry.",
    meta_delivery_failed:
      "Meta rejected this reply. Check the account connection and channel reply window before sending another reply.",
    meta_thread_control_required:
      "Meta currently controls this conversation. Wait until ChatPilot receives conversation control, or ask the owner to update Meta Conversation Routing, then reply again.",
    email_provider_not_configured:
      "Email replies are not configured for this workspace. Ask the owner to check the email connection.",
    email_provider_unavailable:
      "The email provider is temporarily unavailable. Retry this reply.",
    email_status_pending:
      "The email provider has not confirmed the result yet. Refresh the conversation before retrying.",
    invalid_provider_response:
      "The email provider returned an unclear result. Retry this reply to check its status.",
    delivery_retry_window_expired:
      "The safe retry window has expired. Check the email provider before sending this reply again.",
  };
  return messages[code] ?? "Delivery could not be confirmed. Review the account connection and reply window.";
}
