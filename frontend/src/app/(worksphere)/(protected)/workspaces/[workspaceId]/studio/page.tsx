"use client";
import { useParams } from "next/navigation";
import { Studio } from "@/features/product/studio";
export default function Page() {
  return <Studio wid={useParams<{ workspaceId: string }>().workspaceId} />;
}
