"use client";
import { useParams } from "next/navigation";
import { Overview } from "@/features/product/overview";
export default function Page() {
  return <Overview wid={useParams<{ workspaceId: string }>().workspaceId} />;
}
