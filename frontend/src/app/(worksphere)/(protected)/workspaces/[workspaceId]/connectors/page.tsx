"use client";
import { useParams } from "next/navigation";
import { Connectors } from "@/features/product/connectors";
export default function Page() {
  return <Connectors wid={useParams<{ workspaceId: string }>().workspaceId} />;
}
