import { useState } from 'react';

export function AccessTokenPrompt({ onSubmit }: { onSubmit: (token: string) => void }) {
  const [token, setToken] = useState('');
  return (
    <form
      className="mx-auto max-w-md rounded-xl border border-stone-200 bg-white p-6 shadow-xs"
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit(token.trim());
      }}
    >
      <label className="block text-sm font-semibold text-stone-900">
        Dashboard access token
        <input
          type="password"
          autoComplete="off"
          value={token}
          onChange={(e) => setToken(e.target.value)}
          className="mt-2 block w-full rounded-md border border-stone-300 px-3 py-2 text-sm font-normal"
        />
      </label>
      <p className="mt-2 text-xs text-stone-500">This deployment is protected. The token stays in this browser tab only.</p>
      <button
        type="submit"
        disabled={!token.trim()}
        className="mt-4 rounded-lg bg-teal-800 px-4 py-2 text-sm font-semibold text-white hover:bg-teal-900 disabled:opacity-50"
      >
        Continue
      </button>
    </form>
  );
}
