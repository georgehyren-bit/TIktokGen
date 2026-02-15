export type MusicAsset = {
  id: string;
  file_path: string;
  beat_drop_time: number | null;
  bucket: string | null;
};

export type ImageAsset = {
  id: string;
  file_path: string;
  tags: string | null;
  bucket: string | null;
};

export type IntroAsset = {
  id: string;
  file_path: string;
  bucket: string | null;
};
