"use client";
import { useParams } from "next/navigation";
import { Approvals } from "@/features/product/approvals";
export default function Page() {
  return <Approvals wid={useParams<{ workspaceId: string }>().workspaceId} />;
}
