import { Redirect } from "expo-router";
import { ActivityIndicator, View } from "react-native";
import PlatformControlRoomScreen from "../components/platform-control-room";
import { colors } from "../lib/theme";
import { useAuth } from "../providers/auth-provider";

export default function PlatformRoute() {
  const { isReady, token } = useAuth();
  if (!isReady) return <View style={{ flex: 1, alignItems: "center", justifyContent: "center" }}><ActivityIndicator color={colors.primary} /></View>;
  if (!token) return <Redirect href="/" />;
  return <PlatformControlRoomScreen />;
}
