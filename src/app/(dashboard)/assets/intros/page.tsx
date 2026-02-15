'use client';

import { useEffect, useMemo, useState } from 'react';
import { supabase } from '@/lib/supabase';
import type { IntroAsset } from '@/lib/db';
import { Button, Input, Label } from '@/components/Form';
import { Card } from '@/components/Card';
import { PageHeader } from '@/components/PageHeader';

export default function IntroAssetsPage() {
  const [assets, setAssets] = useState<IntroAsset[]>([]);
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [lastUploadedPath, setLastUploadedPath] = useState<string | null>(null);

  const publicUrl = useMemo(() => {
    if (!lastUploadedPath) return null;
    return supabase.storage
      .from('intro-videos')
      .getPublicUrl(lastUploadedPath).data.publicUrl;
  }, [lastUploadedPath]);

  async function refresh() {
    const res = await supabase
      .from('intro_assets')
      .select('id,file_path,bucket')
      .order('id', { ascending: false });

    if (res.error) throw res.error;
    setAssets(res.data ?? []);
  }

  useEffect(() => {
    refresh().catch((e) => setError(e?.message ?? String(e)));
  }, []);

  async function upload() {
    setError(null);
    if (!file) return;

    setBusy(true);
    try {
      const ext = (file.name.split('.').pop() ?? 'mp4').toLowerCase();
      const path = `${crypto.randomUUID()}.${ext}`;

      const up = await supabase.storage.from('intro-videos').upload(path, file, {
        contentType: file.type
      });
      if (up.error) throw up.error;

      const ins = await supabase.from('intro_assets').insert({
        file_path: path,
        bucket: 'intro-videos'
      });
      if (ins.error) throw ins.error;

      setLastUploadedPath(path);
      setFile(null);
      await refresh();
    } catch (e: any) {
      setError(e?.message ?? String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <PageHeader
        title="Intros"
        subtitle="Upload MP4s to the intro-videos bucket and insert into intro_assets."
      />

      <div className="grid gap-6">
        <Card>
          <Label>MP4 File</Label>
          <Input
            type="file"
            accept="video/mp4"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          />

          <div className="mt-3 flex items-center gap-3">
            <Button onClick={upload} disabled={!file || busy}>
              {busy ? 'Uploading...' : 'Upload'}
            </Button>

            {publicUrl ? (
              <a
                className="text-sm text-white/70 hover:text-white"
                href={publicUrl}
                target="_blank"
                rel="noreferrer"
              >
                Preview
              </a>
            ) : null}
          </div>

          {error ? <div className="mt-4 text-sm text-red-300">{error}</div> : null}
        </Card>

        <Card>
          <div className="text-sm font-medium text-white/80">Existing intro_assets</div>
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="text-white/60">
                <tr>
                  <th className="py-2 pr-4">ID</th>
                  <th className="py-2 pr-4">File</th>
                </tr>
              </thead>
              <tbody>
                {assets.map((a) => (
                  <tr key={a.id} className="border-t border-white/10">
                    <td className="py-2 pr-4 text-white/70">{a.id}</td>
                    <td className="py-2 pr-4 text-white/90">{a.file_path}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      </div>
    </div>
  );
}
