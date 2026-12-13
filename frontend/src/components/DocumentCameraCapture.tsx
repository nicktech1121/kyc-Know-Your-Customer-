"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";

interface DocumentCameraCaptureProps {
  slotType: "id_front" | "id_back";
  label: string;
  onCapture: (file: File) => void;
  onClear?: () => void;
  capturedFile?: File | null;
}

export function DocumentCameraCapture({
  slotType,
  label,
  onCapture,
  onClear,
  capturedFile,
}: DocumentCameraCaptureProps) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);

  const [isOpen, setIsOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);

  const stopStream = useCallback(() => {
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
    }
    if (videoRef.current) {
      videoRef.current.srcObject = null;
    }
  }, []);

  useEffect(() => {
    if (!capturedFile) {
      setPreviewUrl(null);
      return;
    }
    const url = URL.createObjectURL(capturedFile);
    setPreviewUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [capturedFile]);

  useEffect(() => {
    return () => {
      stopStream();
    };
  }, [stopStream]);

  const startCamera = async () => {
    setError(null);
    stopStream();

    if (!navigator.mediaDevices?.getUserMedia) {
      setError("La caméra n'est pas disponible sur ce navigateur.");
      return;
    }

    try {
      let stream: MediaStream;
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          audio: false,
          video: {
            facingMode: { ideal: "environment" },
            width: { ideal: 1920 },
            height: { ideal: 1080 },
          },
        });
      } catch {
        stream = await navigator.mediaDevices.getUserMedia({
          audio: false,
          video: true,
        });
      }

      streamRef.current = stream;
      setIsOpen(true);

      requestAnimationFrame(() => {
        if (videoRef.current) {
          videoRef.current.srcObject = stream;
          void videoRef.current.play();
        }
      });
    } catch {
      setError(
        "Accès caméra refusé ou indisponible. Vérifiez les permissions du navigateur."
      );
    }
  };

  const capturePhoto = () => {
    const video = videoRef.current;
    const canvas = canvasRef.current;
    if (!video || !canvas) return;

    const width = video.videoWidth || 1280;
    const height = video.videoHeight || 720;
    canvas.width = width;
    canvas.height = height;

    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    ctx.drawImage(video, 0, 0, width, height);

    canvas.toBlob(
      (blob) => {
        if (!blob) {
          setError("Impossible de générer l'image capturée.");
          return;
        }
        const file = new File([blob], `${slotType}_${Date.now()}.jpg`, {
          type: "image/jpeg",
        });
        stopStream();
        setIsOpen(false);
        onCapture(file);
      },
      "image/jpeg",
      0.92
    );
  };

  const handleRetake = () => {
    if (onClear) {
      onClear();
    }
    void startCamera();
  };

  const handleCancel = () => {
    stopStream();
    setIsOpen(false);
  };

  return (
    <div className="rounded-lg border border-slate-700 bg-slate-900/60 p-4 space-y-3">
      <div className="flex items-center justify-between">
        <span className="font-medium text-slate-100">{label}</span>
        {capturedFile && !isOpen && (
          <span className="text-xs text-emerald-400">Capturé</span>
        )}
      </div>

      {error && (
        <p className="text-sm text-rose-400" role="alert">
          {error}
        </p>
      )}

      {isOpen ? (
        <div className="space-y-3">
          <div className="relative overflow-hidden rounded-md bg-black aspect-video">
            <video
              ref={videoRef}
              autoPlay
              playsInline
              muted
              className="h-full w-full object-cover"
            />
            <div className="pointer-events-none absolute inset-2 rounded border-2 border-dashed border-sky-400/80" />
          </div>

          <div className="flex gap-2">
            <button
              type="button"
              onClick={capturePhoto}
              className="rounded bg-sky-600 px-4 py-2 text-sm font-medium text-white hover:bg-sky-500"
            >
              Prendre la photo
            </button>
            <button
              type="button"
              onClick={handleCancel}
              className="rounded bg-slate-700 px-4 py-2 text-sm font-medium text-slate-200 hover:bg-slate-600"
            >
              Annuler
            </button>
          </div>
        </div>
      ) : previewUrl ? (
        <div className="space-y-3">
          <img
            src={previewUrl}
            alt={label}
            className="max-h-60 w-full rounded-md object-contain bg-black"
          />
          <div className="flex gap-2">
            <button
              type="button"
              onClick={handleRetake}
              className="rounded bg-slate-700 px-4 py-2 text-sm font-medium text-slate-200 hover:bg-slate-600"
            >
              Reprendre
            </button>
            {onClear && (
              <button
                type="button"
                onClick={onClear}
                className="rounded bg-rose-950 px-3 py-2 text-sm font-medium text-rose-300 hover:bg-rose-900"
              >
                Supprimer
              </button>
            )}
          </div>
        </div>
      ) : (
        <button
          type="button"
          onClick={startCamera}
          className="rounded bg-sky-600 px-4 py-2 text-sm font-medium text-white hover:bg-sky-500"
        >
          Filmer / Capturer maintenant
        </button>
      )}

      <canvas ref={canvasRef} className="hidden" />
    </div>
  );
}
