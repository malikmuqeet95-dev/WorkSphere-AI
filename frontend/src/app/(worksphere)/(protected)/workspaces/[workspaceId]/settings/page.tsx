"use client";
import { useParams } from "next/navigation";
import { Settings } from "@/features/product/overview";
export default function Page() {
  return <Settings wid={useParams<{ workspaceId: string }>().workspaceId} />;
}
