import { Redirect, Tabs, router, usePathname, type Href } from "expo-router";
import { useState } from "react";
import { ActivityIndicator, Modal, Pressable, StyleSheet, Text, useWindowDimensions, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { colors } from "../../lib/theme";
import { useAuth } from "../../providers/auth-provider";

const navigationItems = [
  { label: "Home", icon: "⌂", route: "/(tabs)/dashboard" },
  { label: "Inbox", icon: "▤", route: "/(tabs)/inbox" },
  { label: "Knowledge", icon: "◇", route: "/(tabs)/knowledge" },
  { label: "Settings", icon: "⚙", route: "/(tabs)/settings" },
] as const;

export default function TabLayout() {
  const { token, isReady, profile, user, signOut } = useAuth();
  const pathname = usePathname();
  const { width } = useWindowDimensions();
  const [drawerOpen, setDrawerOpen] = useState(false);
  if (!isReady) return <View style={{ flex: 1, alignItems: "center", justifyContent: "center" }}><ActivityIndicator color={colors.primary} /></View>;
  if (!token) return <Redirect href="/" />;

  async function leaveWorkspace() {
    setDrawerOpen(false);
    await signOut();
    router.replace("/");
  }

  return (
    <View style={{ flex: 1 }}>
    <Tabs screenOptions={{
      headerStyle: { backgroundColor: colors.surface },
      headerShadowVisible: false,
      headerTitleAlign: "left",
      headerTitle: () => <Brand />,
      headerLeftContainerStyle: styles.headerLeft,
      headerLeft: () => <Pressable accessibilityRole="button" accessibilityLabel="Open navigation menu" hitSlop={10} onPress={() => setDrawerOpen(true)} style={styles.menuButton}><Text style={styles.menuGlyph}>☰</Text></Pressable>,
      tabBarActiveTintColor: colors.primary,
      tabBarInactiveTintColor: colors.muted,
      tabBarStyle: { borderTopColor: colors.line, height: 62, paddingBottom: 8, paddingTop: 7 },
    }}>
      <Tabs.Screen name="dashboard" options={{ title: "Home", tabBarLabel: "Home" }} />
      <Tabs.Screen name="inbox" options={{ title: "Inbox", tabBarLabel: "Inbox" }} />
      <Tabs.Screen name="knowledge" options={{ title: "Knowledge", tabBarLabel: "Knowledge" }} />
      <Tabs.Screen name="settings" options={{ title: "Settings", tabBarLabel: "Settings" }} />
    </Tabs>
      <Modal visible={drawerOpen} transparent animationType="fade" onRequestClose={() => setDrawerOpen(false)}>
        <View style={styles.modalRoot}>
          <Pressable accessibilityLabel="Close navigation menu" style={StyleSheet.absoluteFill} onPress={() => setDrawerOpen(false)} />
          <SafeAreaView style={[styles.drawer, { width: Math.min(310, width * 0.86) }]}>
            <View style={styles.drawerHeader}><Brand /></View>
            <View style={styles.workspaceCard}>
              <View style={styles.workspaceAvatar}><Text style={styles.workspaceInitial}>{(profile?.workspace.name ?? "C").slice(0, 1).toUpperCase()}</Text></View>
              <View style={styles.workspaceCopy}><Text numberOfLines={1} style={styles.workspaceName}>{profile?.workspace.name ?? "Workspace"}</Text><Text style={styles.workspacePlan}>{profile?.plan ?? "Free"} plan</Text></View>
            </View>
            <View style={styles.divider} />
            <View style={styles.navigationList}>
              {[...navigationItems, ...(profile?.platform_admin ? [{ label: "Control room", icon: "▦", route: "/platform" as const }] : [])].map((item) => {
                const active = pathname.endsWith(item.route.split("/").pop() ?? "");
                return <Pressable key={item.route} accessibilityRole="button" accessibilityState={{ selected: active }} onPress={() => { setDrawerOpen(false); router.replace(item.route as Href); }} style={[styles.navigationItem, active && styles.navigationItemActive]}>
                  <Text style={[styles.navigationIcon, active && styles.navigationTextActive]}>{item.icon}</Text>
                  <Text style={[styles.navigationText, active && styles.navigationTextActive]}>{item.label}</Text>
                </Pressable>;
              })}
            </View>
            <View style={styles.drawerFooter}>
              <View style={styles.userAvatar}><Text style={styles.userInitial}>{(user?.name ?? "U").slice(0, 1).toUpperCase()}</Text></View>
              <View style={styles.userCopy}><Text numberOfLines={1} style={styles.userName}>{user?.name ?? "Account"}</Text><Text numberOfLines={1} style={styles.userEmail}>{user?.email ?? ""}</Text></View>
              <Pressable accessibilityRole="button" accessibilityLabel="Sign out" hitSlop={10} onPress={() => void leaveWorkspace()} style={styles.signOutButton}><Text style={styles.signOutIcon}>↪</Text></Pressable>
            </View>
          </SafeAreaView>
        </View>
      </Modal>
    </View>
  );
}

function Brand() {
  return <View style={styles.brand}><View style={styles.brandMark}><Text style={styles.brandLetter}>C</Text></View><Text style={styles.brandName}>ChatPilot</Text></View>;
}

const styles = StyleSheet.create({
  headerLeft: { paddingLeft: 14 },
  menuButton: { width: 38, height: 38, alignItems: "center", justifyContent: "center", marginRight: 4 },
  menuGlyph: { color: colors.primary, fontSize: 21, fontWeight: "700" },
  brand: { flexDirection: "row", alignItems: "center", gap: 9 },
  brandMark: { width: 34, height: 34, borderRadius: 11, backgroundColor: colors.primary, alignItems: "center", justifyContent: "center" },
  brandLetter: { color: "white", fontSize: 19, fontWeight: "900" },
  brandName: { color: colors.ink, fontSize: 18, fontWeight: "900", letterSpacing: -0.5 },
  modalRoot: { flex: 1, flexDirection: "row", backgroundColor: "#12213a66" },
  drawer: { flex: 1, backgroundColor: colors.surface, paddingHorizontal: 18, paddingTop: 10, paddingBottom: 8, borderTopRightRadius: 20, borderBottomRightRadius: 20 },
  drawerHeader: { minHeight: 58, justifyContent: "center", paddingLeft: 2 },
  workspaceCard: { flexDirection: "row", alignItems: "center", gap: 11, paddingVertical: 15 },
  workspaceAvatar: { width: 42, height: 42, borderRadius: 13, backgroundColor: colors.primarySoft, alignItems: "center", justifyContent: "center" },
  workspaceInitial: { color: colors.primary, fontSize: 18, fontWeight: "800" },
  workspaceCopy: { flex: 1, gap: 3 },
  workspaceName: { color: colors.ink, fontWeight: "800", fontSize: 14 },
  workspacePlan: { color: colors.muted, fontSize: 12, textTransform: "capitalize" },
  divider: { height: 1, backgroundColor: colors.line, marginBottom: 14 },
  navigationList: { gap: 5 },
  navigationItem: { minHeight: 48, borderRadius: 11, flexDirection: "row", alignItems: "center", gap: 12, paddingHorizontal: 12 },
  navigationItemActive: { backgroundColor: colors.primarySoft },
  navigationIcon: { width: 20, textAlign: "center", color: colors.muted, fontSize: 16 },
  navigationText: { color: colors.muted, fontSize: 14 },
  navigationTextActive: { color: colors.primary, fontWeight: "800" },
  drawerFooter: { marginTop: "auto", borderTopWidth: 1, borderColor: colors.line, paddingTop: 14, flexDirection: "row", alignItems: "center", gap: 9 },
  userAvatar: { width: 36, height: 36, borderRadius: 18, backgroundColor: "#f2eaff", alignItems: "center", justifyContent: "center" },
  userInitial: { color: "#8050c8", fontSize: 14, fontWeight: "800" },
  userCopy: { flex: 1, gap: 2 },
  userName: { color: colors.ink, fontWeight: "800", fontSize: 12 },
  userEmail: { color: colors.muted, fontSize: 10 },
  signOutButton: { minWidth: 34, minHeight: 36, alignItems: "center", justifyContent: "center" },
  signOutIcon: { color: colors.muted, fontSize: 19, fontWeight: "800" },
});

