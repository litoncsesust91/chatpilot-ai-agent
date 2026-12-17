import { useEffect, useState } from "react";
import { ActivityIndicator, KeyboardAvoidingView, Platform, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from "react-native";
import { ApiError, api } from "../lib/api";
import { colors } from "../lib/theme";
import { useAuth } from "../providers/auth-provider";

export function AuthScreen() {
  const { signIn, signUp } = useAuth();
  const [mode, setMode] = useState<"login" | "signup">("signup");
  const [recoveryMode, setRecoveryMode] = useState(false);
  const [recoveryEnabled, setRecoveryEnabled] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [workspaceName, setWorkspaceName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    void api<{ enabled: boolean }>("/api/auth/password-reset/config")
      .then(({ enabled }) => setRecoveryEnabled(enabled))
      .catch(() => setRecoveryEnabled(false));
  });

  async function submit() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      if (recoveryMode) {
        if (!recoveryEnabled) {
          setError("Password reset email isn’t configured, so your request was not sent. Contact your administrator.");
          return;
        }
        const result = await api<{ message: string }>("/api/auth/password-reset/request", null, {
          method: "POST", body: JSON.stringify({ email: email.trim() }),
        });
        setNotice(`${result.message} Open the link from your email to choose a new password.`);
      } else if (mode === "signup") {
        await signUp({ email: email.trim(), password, name: name.trim(), workspaceName: workspaceName.trim() || "My workspace" });
      } else {
        await signIn(email.trim(), password);
      }
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : "Could not sign in. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <KeyboardAvoidingView style={styles.root} behavior={Platform.OS === "ios" ? "padding" : undefined}>
      <ScrollView contentContainerStyle={styles.content} keyboardShouldPersistTaps="handled">
        <View style={styles.brandMark}><Text style={styles.brandLetter}>C</Text></View>
        <Text style={styles.eyebrow}>CHATPILOT AI AGENT</Text>
        <Text style={styles.title}>{recoveryMode ? "Reset your password" : mode === "signup" ? "Start your support workspace" : "Welcome back"}</Text>
        <Text style={styles.subtitle}>{recoveryMode ? "Enter your account email. If it matches, we’ll email you a single-use reset link." : "Grounded support drafts, reviewed by your team."}</Text>
        {recoveryMode && !recoveryEnabled ? <Text style={styles.warning}>Password reset email isn’t configured yet. You can enter your email, but a reset link cannot be sent until the administrator sets it up.</Text> : null}

        {!recoveryMode && mode === "signup" && <>
          <Field label="Your name" value={name} onChangeText={setName} autoComplete="name" />
          <Field label="Workspace name" value={workspaceName} onChangeText={setWorkspaceName} autoCapitalize="words" />
        </>}
        <Field label="Email" value={email} onChangeText={setEmail} keyboardType="email-address" autoCapitalize="none" autoComplete="email" />
        {!recoveryMode && <Field label="Password" value={password} onChangeText={setPassword} secureTextEntry autoComplete={mode === "signup" ? "new-password" : "current-password"} />}
        {!recoveryMode && mode === "signup" && <Text style={styles.helper}>Use at least 12 characters.</Text>}
        {error ? <Text accessibilityRole="alert" style={styles.error}>{error}</Text> : null}
        {notice ? <Text accessibilityRole="alert" style={styles.notice}>{notice}</Text> : null}

        <Pressable style={[styles.primaryButton, busy && styles.disabled]} onPress={() => void submit()} disabled={busy}>
          {busy ? <ActivityIndicator color="white" /> : <Text style={styles.primaryText}>{recoveryMode ? "Send reset link" : mode === "signup" ? "Create workspace" : "Sign in"}</Text>}
        </Pressable>
        {recoveryMode ? <Pressable style={styles.switchButton} onPress={() => { setError(""); setNotice(""); setRecoveryMode(false); }}><Text style={styles.switchText}>Back to sign in</Text></Pressable> : <>
          {mode === "login" && <Pressable style={styles.switchButton} onPress={() => { setError(""); setNotice(""); setRecoveryMode(true); }}><Text style={styles.switchText}>Forgot password?</Text></Pressable>}
          <Pressable style={styles.switchButton} onPress={() => { setError(""); setNotice(""); setMode(mode === "signup" ? "login" : "signup"); }}>
            <Text style={styles.switchText}>{mode === "signup" ? "Already have an account? Sign in" : "New to ChatPilot? Create an account"}</Text>
          </Pressable>
        </>}
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

type FieldProps = {
  label: string;
  value: string;
  onChangeText: (value: string) => void;
  secureTextEntry?: boolean;
  keyboardType?: "default" | "email-address";
  autoCapitalize?: "none" | "sentences" | "words" | "characters";
  autoComplete?: "name" | "email" | "new-password" | "current-password";
};

function Field(props: FieldProps) {
  return (
    <View style={styles.field}>
      <Text style={styles.label}>{props.label}</Text>
      <TextInput
        value={props.value}
        onChangeText={props.onChangeText}
        style={styles.input}
        placeholder={props.label}
        placeholderTextColor={colors.muted}
        autoCapitalize={props.autoCapitalize ?? "sentences"}
        autoCorrect={false}
        secureTextEntry={props.secureTextEntry}
        keyboardType={props.keyboardType}
        autoComplete={props.autoComplete}
        textContentType={props.autoComplete === "new-password" || props.autoComplete === "current-password" ? "password" : undefined}
        maxLength={props.label === "Password" ? 128 : 320}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.background },
  content: { flexGrow: 1, justifyContent: "center", padding: 24, paddingBottom: 40 },
  brandMark: { width: 48, height: 48, borderRadius: 15, backgroundColor: colors.primary, alignItems: "center", justifyContent: "center", marginBottom: 20 },
  brandLetter: { color: "white", fontSize: 25, fontWeight: "800" },
  eyebrow: { color: colors.primary, fontSize: 12, fontWeight: "800", letterSpacing: 1.2 },
  title: { color: colors.ink, fontSize: 29, lineHeight: 36, fontWeight: "800", marginTop: 10 },
  subtitle: { color: colors.muted, fontSize: 15, lineHeight: 22, marginTop: 8, marginBottom: 26 },
  field: { marginBottom: 15 },
  label: { color: colors.ink, fontSize: 13, fontWeight: "700", marginBottom: 7 },
  input: { minHeight: 50, borderWidth: 1, borderColor: colors.line, borderRadius: 12, backgroundColor: colors.surface, color: colors.ink, paddingHorizontal: 14, fontSize: 16 },
  helper: { color: colors.muted, fontSize: 12, marginTop: -8, marginBottom: 14 },
  error: { color: colors.danger, backgroundColor: "#fff1f0", padding: 12, borderRadius: 10, marginBottom: 12 },
  notice: { color: "#245e43", backgroundColor: "#eff9f2", padding: 12, borderRadius: 10, marginBottom: 12, lineHeight: 19 },
  warning: { color: "#795c18", backgroundColor: "#fff8e7", padding: 12, borderRadius: 10, marginBottom: 12, lineHeight: 19 },
  primaryButton: { minHeight: 50, borderRadius: 12, backgroundColor: colors.primary, alignItems: "center", justifyContent: "center", marginTop: 7 },
  primaryText: { color: "white", fontSize: 15, fontWeight: "800" },
  disabled: { opacity: 0.65 },
  switchButton: { alignItems: "center", paddingVertical: 18 },
  switchText: { color: colors.primary, fontWeight: "700" },
});

