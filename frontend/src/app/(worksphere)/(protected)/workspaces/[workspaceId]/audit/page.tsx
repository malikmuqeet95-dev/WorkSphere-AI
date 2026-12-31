"use client";
import { useParams } from "next/navigation";
import { Audit } from "@/features/product/overview";
export default function Page() {
  return <Audit wid={useParams<{ workspaceId: string }>().workspaceId} />;
}
