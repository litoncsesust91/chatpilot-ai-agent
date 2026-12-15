import { Redirect } from "expo-router";
import { ActivityIndicator, StyleSheet, View } from "react-native";
import { AuthScreen } from "../components/auth-screen";
import { useAuth } from "../providers/auth-provider";
import { colors } from "../lib/theme";

export default function IndexScreen() {
  const { token, isReady } = useAuth();
  if (!isReady) {
    return <View style={styles.loading}><ActivityIndicator color={colors.primary} /></View>;
  }
  return token ? <Redirect href="/(tabs)/dashboard" /> : <AuthScreen />;
}

const styles = StyleSheet.create({ loading: { flex: 1, alignItems: "center", justifyContent: "center" } });

