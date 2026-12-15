#define UNICODE
#include <windows.h>
#include <wchar.h>
int WINAPI WinMain(HINSTANCE h,HINSTANCE prev,LPSTR args,int show){
 wchar_t dir[32768],exe[32768],cmd[]=L"pythonw.exe -B start.py";
 if (!GetModuleFileNameW(NULL,dir,32600)) return 1;
 *wcsrchr(dir,L'\\')=0;
 wcscat(dir,L"\\runtime");
 wcscpy(exe,dir); wcscat(exe,L"\\pythonw.exe");
 STARTUPINFOW si={sizeof(si)}; PROCESS_INFORMATION p={0};
 if(!CreateProcessW(exe,cmd,NULL,NULL,FALSE,0,NULL,dir,&si,&p)){
 MessageBoxW(NULL,L"Extract the complete ZIP first. Windows x64 required.",L"Animation Benchmark",MB_ICONERROR);return 1;}
 WaitForSingleObject(p.hProcess,INFINITE); DWORD code=0;GetExitCodeProcess(p.hProcess,&code);
 if(code)MessageBoxW(NULL,L"Benchmark stopped. Check benchmark-error.txt in the extracted folder.",L"Animation Benchmark",MB_ICONERROR);
 return code;
}
