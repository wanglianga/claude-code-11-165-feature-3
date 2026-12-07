import {
  api, Build, Defect, EventLog, Installation, Product, ProtocolInfo,
  Run, Slot, User, SigningProtocol, SigningIdentity, ReleaseArtifact,
  RootStatement, ClientDevice, ClientImport, InstallReport, Challenge,
} from "./api";
import { useCallback, useEffect, useState } from "react";

export interface PlatformData {
  me: User;
  users: User[];
  products: Product[];
  defects: Defect[];
  builds: Build[];
  runs: Run[];
  slots: Slot[];
  installations: Installation[];
  events: EventLog[];
  protocol: ProtocolInfo;
  clock: number;
  signingProtocol: SigningProtocol;
  identities: SigningIdentity[];
  artifacts: ReleaseArtifact[];
  rootStatements: RootStatement[];
  devices: ClientDevice[];
  clientImports: ClientImport[];
  installReports: InstallReport[];
  challenges: Challenge[];
}

export function usePlatformData(userName: string) {
  const [data, setData] = useState<PlatformData | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    if (!userName) return;
    try {
      const [me, users, products, defects, builds, runs, slots,
        installations, events, protocol, clock, signingProtocol, identities,
        artifacts, rootStatements, devices, clientImports, installReports,
        challenges] = await Promise.all([
        api.get<User>("/api/me"),
        api.get<User[]>("/api/users"),
        api.get<Product[]>("/api/products"),
        api.get<Defect[]>("/api/defects"),
        api.get<Build[]>("/api/builds"),
        api.get<Run[]>("/api/runs"),
        api.get<Slot[]>("/api/slots"),
        api.get<Installation[]>("/api/installations"),
        api.get<EventLog[]>("/api/events?limit=300"),
        api.get<ProtocolInfo>("/api/protocol"),
        api.get<{ sim_minute: number }>("/api/clock"),
        api.get<SigningProtocol>("/api/signing/protocol"),
        api.get<SigningIdentity[]>("/api/signing/identities"),
        api.get<ReleaseArtifact[]>("/api/signing/artifacts"),
        api.get<RootStatement[]>("/api/signing/root-statements"),
        api.get<ClientDevice[]>("/api/clients"),
        api.get<ClientImport[]>("/api/clients/imports"),
        api.get<InstallReport[]>("/api/clients/reports"),
        api.get<Challenge[]>("/api/clients/challenges"),
      ]);
      setData({
        me, users, products, defects, builds, runs, slots,
        installations, events, protocol, clock: clock.sim_minute,
        signingProtocol, identities, artifacts, rootStatements,
        devices, clientImports, installReports, challenges,
      });
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    }
  }, [userName]);

  useEffect(() => {
    refresh();
    const t = setInterval(refresh, 2000);
    return () => clearInterval(t);
  }, [refresh]);

  return { data, error, refresh };
}

export async function tick(minutes: number) {
  return api.post<{ sim_minute: number }>("/api/clock/tick", { minutes });
}
