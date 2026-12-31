"use client";
import { useParams } from "next/navigation";
import { Reports } from "@/features/product/reports";
export default function Page() {
  return <Reports wid={useParams<{ workspaceId: string }>().workspaceId} />;
}
