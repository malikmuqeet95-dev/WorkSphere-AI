import { AcceptInvite } from "@/features/product/members";
import { Overview } from "@/features/product/overview";
export default function Page() {
  return (
    <div className="productStack">
      <AcceptInvite />
      <Overview />
    </div>
  );
}
