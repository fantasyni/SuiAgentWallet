import { useAuthStore } from '@/stores/auth';
import { PageShell } from '@/components/layout/PageShell';
import { AgentActivityPanel } from '@/pages/WalletPage/AgentActivityPanel';

export default function AgentActivityPage() {
  const user = useAuthStore((s) => s.user);

  return (
    <PageShell title="交易记录">
      {user?.suiAddress ? (
        <AgentActivityPanel ownerAddress={user.suiAddress} />
      ) : (
        <div className="flex h-64 items-center justify-center">
          <p className="text-muted-foreground text-sm">Connect a wallet to view activity.</p>
        </div>
      )}
    </PageShell>
  );
}
