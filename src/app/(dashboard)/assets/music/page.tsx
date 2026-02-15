'use client';

import { useEffect, useMemo, useState } from 'react';
import { supabase } from '@/lib/supabase';
import type { MusicAsset } from '@/lib/db';
import { Button, Input, Label } from '@/components/Form';
import { Card } from '@/components/Card';
import { PageHeader } from '@/components/PageHeader';

export default function MusicAssetsPage() {
  const [assets, setAssets] = useState<MusicAsset[]>([]);
  const [file, setFile] = useState<File | null>(null);
  const [uploadedPath, setUploadedPath] = useState<string | null>(null);
  const [beatDropTime, setBeatDropTime] = useState<string>('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const publicUrl = useMemo(() => {
    if (!uploadedPath) return null;
    return supabase.storage.from('music').getPublicUrl(uploadedPath).data.publicUrl;
  }, [uploadedPath]);

  async function refresh() {
    const res = await supabase
      .from('music_assets')
      .select('id,file_path,beat_drop_time,bucket')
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
      const ext = (file.name.split('.').pop() ?? 'mp3').toLowerCase();
      const path = `${crypto.randomUUID()}.${ext}`;

      const up = await supabase.storage.from('music').upload(path, file, {
        contentType: file.type
      });
      if (up.error) throw up.error;

      setUploadedPath(path);
      setBeatDropTime('');
      await refresh();
    } catch (e: any) {
      setError(e?.message ?? String(e));
    } finally {
      setBusy(false);
    }
  }

  async function saveMetadata() {
    setError(null);
    if (!uploadedPath) return;

    const beat = Number(beatDropTime);
    if (!Number.isFinite(beat)) {
      setError('Beat Drop Time must be a number');
      return;
    }

    setBusy(true);
    try {
      const ins = await supabase.from('music_assets').insert({
        file_path: uploadedPath,
        beat_drop_time: beat,
        bucket: 'music'
      });
      if (ins.error) throw ins.error;

      setUploadedPath(null);
      setFile(null);
      setBeatDropTime('');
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
        title="Music"
        subtitle="Upload MP3s to the music bucket, then save Beat Drop Time into music_assets."
      />

      <div className="grid gap-6">
        <Card>
          <div className="grid gap-4 md:grid-cols-2">
            <div>
              <Label>MP3 File</Label>
              <Input
                type="file"
                accept="audio/mpeg,audio/mp3"
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              />
              <div className="mt-3">
                <Button onClick={upload} disabled={!file || busy}>
                  {busy ? 'Uploading...' : 'Upload'}
                </Button>
              </div>
            </div>

            <div>
              <Label>After upload: Beat Drop Time</Label>
              <Input
                placeholder="e.g. 12.5"
                value={beatDropTime}
                onChange={(e) => setBeatDropTime(e.target.value)}
                disabled={!uploadedPath || busy}
              />
              <div className="mt-3 flex items-center gap-3">
                <Button onClick={saveMetadata} disabled={!uploadedPath || busy}>
                  Save Metadata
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
            </div>
          </div>

          {error ? <div className="mt-4 text-sm text-red-300">{error}</div> : null}
        </Card>

        <Card>
          <div className="text-sm font-medium text-white/80">Existing music_assets</div>
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="text-white/60">
                <tr>
                  <th className="py-2 pr-4">ID</th>
                  <th className="py-2 pr-4">File</th>
                  <th className="py-2 pr-4">Beat Drop</th>
                </tr>
              </thead>
              <tbody>
                {assets.map((a) => (
                  <tr key={a.id} className="border-t border-white/10">
                    <td className="py-2 pr-4 text-white/70">{a.id}</td>
                    <td className="py-2 pr-4 text-white/90">{a.file_path}</td>
                    <td className="py-2 pr-4 text-white/90">{a.beat_drop_time}</td>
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
