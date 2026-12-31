"use client";
import { useParams } from "next/navigation";
import { Feedback } from "@/features/product/feedback";
export default function Page() {
  return <Feedback wid={useParams<{ workspaceId: string }>().workspaceId} />;
}
