"use client";
import { useParams } from "next/navigation";
import { Intelligence } from "@/features/product/intelligence";
export default function Page() {
  return <Intelligence wid={useParams<{ workspaceId: string }>().workspaceId} />;
}
