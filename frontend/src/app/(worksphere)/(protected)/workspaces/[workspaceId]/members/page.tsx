"use client";
import { useParams } from "next/navigation";
import { Members } from "@/features/product/members";
export default function Page() {
  return <Members wid={useParams<{ workspaceId: string }>().workspaceId} />;
}
