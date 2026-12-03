=====================================================================
   DINITH FARM - MEAT DISTRIBUTION
   HOW TO INSTALL ON A NEW COMPUTER  (Windows 10 / 11)
=====================================================================

You need:  a Windows 10 or 11 computer  +  internet (only for setup)
Time:      about 5 - 10 minutes


---------------------------------------------------------------------
 STEP 1 - Put the program folder in the right place
---------------------------------------------------------------------

  1. Copy  DinithFarmApp_Clean_Install.zip  to the new computer.
  2. Right-click the zip  ->  "Extract All..."
  3. Extract it to the C: drive, so you get this folder:

          C:\DinithFarmApp

  IMPORTANT: Do NOT put it inside "Program Files".
             Windows does not allow the program to save data there.


---------------------------------------------------------------------
 STEP 2 - Run the installer (only once)
---------------------------------------------------------------------

  1. Open the folder  C:\DinithFarmApp
  2. Double-click   Setup_and_Install.bat

     - A black window opens and installs everything by itself.
     - If Windows shows a blue "Windows protected your PC" box:
         click  "More info"  ->  "Run anyway"
     - If it asks "Do you want to allow this app to make changes?":
         click  "Yes"   (this installs Python)

  3. Wait until you see:   Setup complete!
  4. Press any key to close the window.


---------------------------------------------------------------------
 STEP 3 - Open the program
---------------------------------------------------------------------

  On the Desktop you will now have a new icon:

          Dinith Farm Distribution

  Double-click it to open the program.  (Use this icon every day.)


---------------------------------------------------------------------
 STEP 4 - First login
---------------------------------------------------------------------

          Username:  admin
          Password:  1234

  Please change the password right away:
     Settings  ->  Account & Backup  ->  Account Security


=====================================================================
 MOVING YOUR DATA FROM THE OLD COMPUTER
=====================================================================

  On the OLD computer:
     1. Open the program.
     2. Click "Backup Now" (left menu) or
        Settings  ->  Account & Backup  ->  "Backup Database Now"
     3. Save the backup file straight onto a USB drive.

  On the NEW computer:
     1. Open the program and log in.
     2. Settings  ->  Account & Backup  ->  "Restore Data from Backup File (.db)"
     3. Choose the backup file from the USB drive  ->  click "Yes".
     4. The program restarts with all your old data.
        Log in with the OLD computer's username and password.


=====================================================================
 IF SOMETHING GOES WRONG
=====================================================================

  "Python could not be installed automatically"
     -> Check the internet and run Setup_and_Install.bat again.
     -> Or install Python yourself:
          go to  www.python.org/downloads/windows
          download "Windows installer (64-bit)" for Python 3.12
          when installing, TICK the box  "Add python.exe to PATH"
        then double-click Setup_and_Install.bat again.

  "Installing the libraries failed"
     -> No internet. Connect and run Setup_and_Install.bat again.

  "This folder is write-protected"
     -> The folder is in the wrong place. Move it to  C:\DinithFarmApp
        and run Setup_and_Install.bat again.

  The Desktop icon is missing
     -> Open C:\DinithFarmApp and double-click  Run_DinithFarm.bat

  The program does not open
     -> Look at the file  C:\DinithFarmApp\logs\error.log
        and send it to your support person.

  Forgot the password
     -> Restore a backup made when you knew the password, or ask your
        support person for help.


=====================================================================
 GOOD HABITS
=====================================================================

  - Take a backup every day ("Backup Now" in the left menu). The app
    reminds you after login when today's backup is missing.
    Save it onto a USB drive.
  - Keep that USB drive away from the computer (fire / theft).
  - Do not delete or move the file  dinith_farm.db  - it holds all
    your data.
  - Do not run Setup_and_Install.bat again unless something is broken
    (running it again is safe - your data is kept).
=====================================================================
