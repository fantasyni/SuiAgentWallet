import { lazy, useEffect, type ComponentType, type LazyExoticComponent } from 'react';
import { lazyImportWithRetry } from '@/lib/lazyImportWithRetry';
import { queryClient } from '@/lib/queryClient';
import { QUERY_KEYS } from '@/controllers/API/helpers/constants';
import { fetchFlow } from '@/pages/FlowPage/fetchFlow';

function lazyPage<T extends ComponentType<unknown>>(
  loader: () => Promise<{ default: T }>
): LazyExoticComponent<T> {
  return lazy(() => lazyImportWithRetry(loader));
}

/**
 * If the current URL is `/workflows/:id` (not `/new`), fire the GET /flows/:id
 * request in parallel with the FlowPage chunk download so the useQuery inside
 * FlowPage finds either a hot cache entry or an already-in-flight promise
 * instead of starting the API call only after the chunk is parsed.
 *
 * Safe to call on every FlowPage import: `prefetchQuery` respects `staleTime`
 * and deduplicates in-flight requests.
 */
function prefetchFlowForCurrentUrl(): void {
  if (typeof window === 'undefined') return;
  const match = window.location.pathname.match(/\/workflows\/([^/?#]+)/);
  const id = match?.[1];
  if (!id || id === 'new' || id === 'templates') return;
  void queryClient.prefetchQuery({
    queryKey: QUERY_KEYS.FLOW(id),
    queryFn: () => fetchFlow(id),
    staleTime: 30_000,
  });
}

/** Dynamic import factories — reused for React.lazy and route prefetch. */
export const loadLoginPage = () => import('../pages/LoginPage');
export const loadAuthCallbackPage = () => import('../pages/AuthCallbackPage');
export const loadChatView = () => import('../pages/ChatView');
export const loadHomePage = () => import('../pages/HomePage');
export const loadDashboardPage = () => import('../pages/DashboardPage');
export const loadFlowPage = () => {
  prefetchFlowForCurrentUrl();
  return import('../pages/FlowPage');
};
export const loadWorkflowListPage = () => import('../pages/WorkflowListPage');
export const loadExecutionPage = () => import('../pages/ExecutionPage');
export const loadCronPage = () => import('../pages/CronPage');
export const loadTemplatesPage = () => import('../pages/TemplatesPage');
export const loadPlaygroundPage = () => import('../pages/PlaygroundPage');
export const loadChatWorkflowTemplatesPage = () =>
  import('../pages/ChatWorkflowTemplatesPage');
export const loadKnowledgePage = () => import('../pages/KnowledgePage');
export const loadToolsPage = () => import('../pages/ToolsPage');
export const loadMCPPage = () => import('../pages/MCPPage');
export const loadSkillsPage = () => import('../pages/SkillsPage');
export const loadWebhooksPage = () => import('../pages/WebhooksPage');
export const loadChannelsPage = () => import('../pages/ChannelsPage');
export const loadAdminPage = () => import('../pages/AdminPage');
export const loadSettingsPage = () => import('../pages/SettingsPage');
export const loadDocsPage = () => import('../pages/DocsPage');
export const loadFolderPage = () => import('../pages/FolderPage');
export const loadTasksPage = () => import('../pages/TasksPage');
export const loadCodingProjectsPage = () => import('../pages/CodingProjects');
export const loadWalletPage = () => import('../pages/WalletPage');
export const loadDelegationPage = () => import('../pages/DelegationPage');
export const loadAgentActivityPage = () => import('../pages/AgentActivityPage');

export const LoginPage = lazyPage(loadLoginPage);
export const AuthCallbackPage = lazyPage(loadAuthCallbackPage);
export const ChatView = lazyPage(loadChatView);
export const HomePage = lazyPage(loadHomePage);
export const DashboardPage = lazyPage(loadDashboardPage);
export const FlowPage = lazyPage(loadFlowPage);
export const WorkflowListPage = lazyPage(loadWorkflowListPage);
export const ExecutionPage = lazyPage(loadExecutionPage);
export const CronPage = lazyPage(loadCronPage);
export const TemplatesPage = lazyPage(loadTemplatesPage);
export const PlaygroundPage = lazyPage(loadPlaygroundPage);
export const ChatWorkflowTemplatesPage = lazyPage(loadChatWorkflowTemplatesPage);
export const KnowledgePage = lazyPage(loadKnowledgePage);
export const ToolsPage = lazyPage(loadToolsPage);
export const MCPPage = lazyPage(loadMCPPage);
export const SkillsPage = lazyPage(loadSkillsPage);
export const WebhooksPage = lazyPage(loadWebhooksPage);
export const ChannelsPage = lazyPage(loadChannelsPage);
export const AdminPage = lazyPage(loadAdminPage);
export const SettingsPage = lazyPage(loadSettingsPage);
export const DocsPage = lazyPage(loadDocsPage);
export const FolderPage = lazyPage(loadFolderPage);
export const TasksPage = lazyPage(loadTasksPage);
export const CodingProjectsPage = lazyPage(loadCodingProjectsPage);
export const WalletPage = lazyPage(loadWalletPage);
export const DelegationPage = lazyPage(loadDelegationPage);
export const AgentActivityPage = lazyPage(loadAgentActivityPage);

const prefetchByHref: Record<string, () => void> = {
  '/home': () => {
    void loadChatView();
  },
  '/overview': () => {
    void loadHomePage();
  },
  '/dashboard': () => {
    void loadDashboardPage();
  },
  '/workflows': () => {
    void loadWorkflowListPage();
  },
  '/workflows/new': () => {
    void loadFlowPage();
  },
  '/playground': () => {
    void loadPlaygroundPage();
  },
  '/chat-workflow-templates': () => {
    void loadChatWorkflowTemplatesPage();
  },
  '/templates': () => {
    void loadTemplatesPage();
  },
  '/cron': () => {
    void loadCronPage();
  },
  '/wallet': () => {
    void loadWalletPage();
  },
  '/delegations': () => {
    void loadDelegationPage();
  },
  '/agent-activity': () => {
    void loadAgentActivityPage();
  },
  '/knowledge': () => {
    void loadKnowledgePage();
  },
  '/folders': () => {
    void loadFolderPage();
  },
  '/tools': () => {
    void loadToolsPage();
  },
  '/mcp': () => {
    void loadMCPPage();
  },
  '/skills': () => {
    void loadSkillsPage();
  },
  '/webhooks': () => {
    void loadWebhooksPage();
  },
  '/channels': () => {
    void loadChannelsPage();
  },
  '/docs': () => {
    void loadDocsPage();
  },
  '/settings': () => {
    void loadSettingsPage();
  },
  '/admin': () => {
    void loadAdminPage();
  },
  '/tasks': () => {
    void loadTasksPage();
  },
};

/**
 * Warm the route chunk for a nav href (hover/focus). No-op for unknown paths.
 *
 * Also handles dynamic `/workflows/:id` links by warming the FlowPage chunk
 * and prefetching the flow data so a click feels instant.
 */
export function prefetchRoute(href: string): void {
  const rawPath = href.split('?')[0] ?? href;
  const path = rawPath.replace(/\/$/, '') || '/';
  const run = prefetchByHref[path];
  if (run) {
    run();
    return;
  }
  const flowMatch = path.match(/^\/workflows\/([^/]+)$/);
  if (flowMatch && flowMatch[1] !== 'new') {
    void loadFlowPage();
    void queryClient.prefetchQuery({
      queryKey: QUERY_KEYS.FLOW(flowMatch[1]!),
      queryFn: () => fetchFlow(flowMatch[1]!),
      staleTime: 30_000,
    });
  }
}

/**
 * Routes we eagerly warm during browser idle time. These are the most
 * commonly-visited destinations right after landing on Home, so prewarming
 * them shaves the first-click chunk fetch (~100–300 ms on slow 4G) down to
 * a cache hit.
 *
 * Keep this list short — prewarming too much will compete with real user
 * work and hurt LCP on cold loads. 4–5 entries is the sweet spot.
 */
const PREWARM_TOP_ROUTES: ReadonlyArray<() => Promise<unknown>> = [
  loadHomePage,
  loadDashboardPage,
  loadWorkflowListPage,
  loadKnowledgePage,
  loadSettingsPage,
];

type RicFn = (cb: () => void, opts?: { timeout?: number }) => number;
type CicFn = (id: number) => void;

/**
 * Hook that, after mount, waits until the browser is idle and then
 * progressively warms the top route chunks. Falls back to a short
 * `setTimeout` on browsers without `requestIdleCallback` (Safari).
 *
 * Safe to call multiple times — chunk loads are memoized by the bundler
 * so re-invoking `load*Page()` is a no-op after the first run.
 */
export function usePrewarmRoutes(): void {
  useEffect(() => {
    const ric = (window as unknown as { requestIdleCallback?: RicFn })
      .requestIdleCallback;
    const cic = (window as unknown as { cancelIdleCallback?: CicFn })
      .cancelIdleCallback;

    const schedule: (cb: () => void) => number = ric
      ? (cb) => ric(cb, { timeout: 2000 })
      : (cb) => window.setTimeout(cb, 1200);
    const cancel: (id: number) => void = cic
      ? (id) => cic(id)
      : (id) => window.clearTimeout(id);

    const handles: number[] = PREWARM_TOP_ROUTES.map((load) =>
      schedule(() => {
        void load().catch(() => {});
      })
    );

    return () => {
      handles.forEach(cancel);
    };
  }, []);
}
