export interface AuthUser {
  id: string;
  username: string;
  email: string;
  role: string;
  is_superuser: boolean;
  permissions: string[];
  roles: string[];
  default_workspace_id: string | null;
  displayName?: string;
  avatar?: string | null;
  oauthProvider?: string;
  suiAddress?: string;
}

export function mapApiUser(data: Record<string, unknown>): AuthUser {
  return {
    id: (data.user_id as string) || '',
    username: (data.username as string) || '',
    email: (data.email as string) || '',
    role: (data.role as string) || 'user',
    is_superuser: (data.is_superuser as boolean) || false,
    permissions: (data.permissions as string[]) || [],
    roles: (data.roles as string[]) || ['user'],
    default_workspace_id: (data.default_workspace_id as string) || null,
    displayName: (data.display_name as string) || (data.username as string) || '',
  };
}

export function isAdminUser(user?: AuthUser | null): boolean {
  return user?.role === 'admin' || user?.is_superuser === true;
}

export function userHasPermissions(
  user: AuthUser | null | undefined,
  ...keys: string[]
): boolean {
  if (!user) return false;
  if (user.is_superuser) return true;
  return keys.every((k) => user.permissions.includes(k));
}

export function userHasAnyPermission(
  user: AuthUser | null | undefined,
  ...keys: string[]
): boolean {
  if (!user) return false;
  if (user.is_superuser) return true;
  return keys.some((k) => user.permissions.includes(k));
}
