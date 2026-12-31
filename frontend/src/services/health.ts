export type BackendHealth = {
  status: "online" | "offline";
};

export async function getBackendHealth(): Promise<BackendHealth> {
  const baseUrl = process.env.BACKEND_API_URL ?? "http://127.0.0.1:8000";

  try {
    const response = await fetch(`${baseUrl.replace(/\/+$/, "")}/api/v1/ready`, {
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    });

    if (!response.ok) {
      return { status: "offline" };
    }

    const data: unknown = await response.json();

    if (
      typeof data === "object" &&
      data !== null &&
      "status" in data &&
      data.status === "ready"
    ) {
      return { status: "online" };
    }

    return { status: "offline" };
  } catch {
    return { status: "offline" };
  }
}
