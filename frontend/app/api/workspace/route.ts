function retired(): Response {
  return Response.json(
    { error: "Legacy workspace endpoint has been retired. Use the versioned organization API." },
    { status: 410, headers: { "cache-control": "no-store" } },
  );
}

export const GET = retired;
export const PUT = retired;
