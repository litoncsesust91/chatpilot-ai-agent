import { Redirect, Tabs } from "expo-router";
import { ActivityIndicator, View } from "react-native";
import { colors } from "../../lib/theme";
import { useAuth } from "../../providers/auth-provider";

export default function TabLayout() {
  const { token, isReady } = useAuth();
  if (!isReady) return <View style={{ flex: 1, alignItems: "center", justifyContent: "center" }}><ActivityIndicator color={colors.primary} /></View>;
  if (!token) return <Redirect href="/" />;
  return (
    <Tabs screenOptions={{
      headerStyle: { backgroundColor: colors.surface },
      headerTitleStyle: { color: colors.ink, fontWeight: "800" },
      tabBarActiveTintColor: colors.primary,
      tabBarInactiveTintColor: colors.muted,
      tabBarStyle: { borderTopColor: colors.line, height: 62, paddingBottom: 8, paddingTop: 7 },
    }}>
      <Tabs.Screen name="dashboard" options={{ title: "Home", tabBarLabel: "Home" }} />
      <Tabs.Screen name="inbox" options={{ title: "Inbox", tabBarLabel: "Inbox" }} />
      <Tabs.Screen name="knowledge" options={{ title: "Knowledge", tabBarLabel: "Knowledge" }} />
      <Tabs.Screen name="settings" options={{ title: "Settings", tabBarLabel: "Settings" }} />
    </Tabs>
  );
}

