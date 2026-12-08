import React, { useEffect, useState } from "react";
import {
  ActivityIndicator,
  FlatList,
  SafeAreaView,
  Share,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from "react-native";
import { ResizeMode, Video } from "expo-av";
import * as ImagePicker from "expo-image-picker";

const API_BASE = process.env.EXPO_PUBLIC_API_URL || "http://10.0.2.2:8000";

interface ClipItem {
  rank: number;
  file: string;
  title: string;
  type: string;
  score: number;
  why: string;
  caption: string;
  hashtags: string[];
  video_url: string;
}

interface JobResponse {
  job_id: string;
  status: string;
  stage: string;
  progress: number;
  source_title?: string;
  error?: string;
  clips: ClipItem[];
}

export default function App() {
  const [url, setUrl] = useState("");
  const [topic, setTopic] = useState("general");
  const [job, setJob] = useState<JobResponse | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!job || job.status === "completed" || job.status === "failed") return;
    const id = setInterval(async () => {
      try {
        const res = await fetch(`${API_BASE}/api/jobs/${job.job_id}`);
        if (res.ok) setJob(await res.json());
      } catch {
        // retry
      }
    }, 2500);
    return () => clearInterval(id);
  }, [job]);

  async function submitUrl() {
    if (!url.trim()) return;
    setLoading(true);
    try {
      const res = await fetch(`${API_BASE}/api/jobs`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: url.trim(), topic, clips: 5 }),
      });
      setJob(await res.json());
    } finally {
      setLoading(false);
    }
  }

  async function pickLocalVideo() {
    const picked = await ImagePicker.launchImageLibraryAsync({ mediaTypes: ["videos"] });
    if (picked.canceled || !picked.assets[0]) return;
    setLoading(true);
    try {
      const asset = picked.assets[0];
      const form = new FormData();
      form.append("file", {
        uri: asset.uri,
        name: asset.fileName || "video.mp4",
        type: asset.mimeType || "video/mp4",
      } as unknown as Blob);
      form.append("topic", topic);
      const res = await fetch(`${API_BASE}/api/jobs/upload`, { method: "POST", body: form });
      setJob(await res.json());
    } finally {
      setLoading(false);
    }
  }

  return (
    <SafeAreaView style={styles.root}>
      <Text style={styles.header}>ViralClip</Text>
      <View style={styles.card}>
        <TextInput
          style={styles.input}
          placeholder="Paste YouTube / Twitch / Kick URL"
          placeholderTextColor="#71717a"
          value={url}
          onChangeText={setUrl}
          autoCapitalize="none"
        />
        <TextInput
          style={styles.input}
          placeholder="Topic (e.g. podcast, gaming)"
          placeholderTextColor="#71717a"
          value={topic}
          onChangeText={setTopic}
        />
        <View style={styles.row}>
          <TouchableOpacity style={styles.primaryBtn} onPress={submitUrl} disabled={loading}>
            <Text style={styles.btnText}>{loading ? "Starting..." : "Clip URL"}</Text>
          </TouchableOpacity>
          <TouchableOpacity style={styles.secondaryBtn} onPress={pickLocalVideo} disabled={loading}>
            <Text style={styles.btnText}>Upload Video</Text>
          </TouchableOpacity>
        </View>
      </View>

      {job && job.status !== "completed" && (
        <View style={styles.statusBox}>
          <ActivityIndicator color="#3b82f6" />
          <Text style={styles.statusText}>
            {job.stage} ({job.progress}%)
          </Text>
        </View>
      )}

      <FlatList
        data={job?.clips || []}
        keyExtractor={(item) => String(item.rank)}
        contentContainerStyle={{ paddingBottom: 40 }}
        renderItem={({ item }) => (
          <View style={styles.clipCard}>
            <Video
              source={{ uri: `${API_BASE}${item.video_url}` }}
              style={styles.video}
              useNativeControls
              resizeMode={ResizeMode.COVER}
            />
            <View style={styles.clipBody}>
              <Text style={styles.rankText}>
                #{item.rank} · Virality {item.score}/100 · {item.type}
              </Text>
              <Text style={styles.clipTitle}>{item.title}</Text>
              <Text style={styles.whyText}>{item.why}</Text>
              <TouchableOpacity
                style={styles.shareBtn}
                onPress={() =>
                  Share.share({
                    message: `${item.caption} ${item.hashtags.join(" ")}\n${API_BASE}${item.video_url}`,
                  })
                }
              >
                <Text style={styles.btnText}>Share Clip & Caption</Text>
              </TouchableOpacity>
            </View>
          </View>
        )}
      />
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: "#09090b", padding: 16 },
  header: { fontSize: 26, fontWeight: "700", color: "#fff", marginBottom: 12 },
  card: { backgroundColor: "#18181b", borderRadius: 16, padding: 14, gap: 10, marginBottom: 14 },
  input: { backgroundColor: "#09090b", color: "#fff", borderRadius: 10, padding: 12, borderWidth: 1, borderColor: "#27272a" },
  row: { flexDirection: "row", gap: 10 },
  primaryBtn: { flex: 1, backgroundColor: "#2563eb", padding: 12, borderRadius: 10, alignItems: "center" },
  secondaryBtn: { flex: 1, backgroundColor: "#27272a", padding: 12, borderRadius: 10, alignItems: "center" },
  btnText: { color: "#fff", fontWeight: "600" },
  statusBox: { flexDirection: "row", alignItems: "center", gap: 10, marginBottom: 12 },
  statusText: { color: "#d4d4d8" },
  clipCard: { backgroundColor: "#18181b", borderRadius: 16, overflow: "hidden", marginBottom: 16 },
  video: { width: "100%", aspectRatio: 9 / 16, backgroundColor: "#000" },
  clipBody: { padding: 14, gap: 6 },
  rankText: { color: "#34d399", fontWeight: "700", fontSize: 12 },
  clipTitle: { color: "#fff", fontSize: 16, fontWeight: "600" },
  whyText: { color: "#a1a1aa", fontSize: 13 },
  shareBtn: { marginTop: 8, backgroundColor: "#27272a", padding: 10, borderRadius: 8, alignItems: "center" },
});
